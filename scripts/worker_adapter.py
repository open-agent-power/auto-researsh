#!/usr/bin/env python3
"""Standard-library worker adapter for ar-swe CommandWorker.

Reads AR_SWE_REQUEST_FILE and AR_SWE_WORKDIR, validates the request schema,
and either executes a zero-mutation dry-run or invokes an explicit coding CLI
(codex, claude, gemini) via argv without shell=True.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
from typing import Any


def load_request(request_file: str) -> dict[str, Any]:
    path = pathlib.Path(request_file)
    if not path.is_file():
        raise ValueError(f"AR_SWE_REQUEST_FILE does not exist: {request_file}")
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("WorkerRequest JSON root must be an object")

    run_id = str(data.get("run_id", "")).strip()
    attempt = data.get("attempt")
    work_item = data.get("work_item")
    if not run_id:
        raise ValueError("WorkerRequest.run_id is required")
    if not isinstance(attempt, int) or attempt < 1:
        raise ValueError("WorkerRequest.attempt must be a positive integer")
    if not isinstance(work_item, dict):
        raise ValueError("WorkerRequest.work_item must be an object")
    if not str(work_item.get("id", "")).strip():
        raise ValueError("WorkerRequest.work_item.id is required")
    if not str(work_item.get("title", "")).strip():
        raise ValueError("WorkerRequest.work_item.title is required")
    return data


def build_compact_prompt(req: dict[str, Any]) -> str:
    work_item = req.get("work_item") or {}
    task_id = str(work_item.get("id", "")).strip()
    title = str(work_item.get("title", "")).strip()
    prompt_body = str(work_item.get("prompt", "")).strip()
    diagnostics = req.get("prior_diagnostics") or []
    assets = req.get("injected_assets") or []

    previous_failure_summary = (
        "; ".join(str(d).strip() for d in diagnostics if str(d).strip())
        if diagnostics
        else "none"
    )

    asset_lines: list[str] = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        aid = str(asset.get("id", "")).strip()
        atitle = str(asset.get("title", "")).strip()
        apath = str(asset.get("path", "")).strip()
        if aid:
            detail = f"{aid} ({apath})" if apath else aid
            if atitle:
                detail = f"{detail}: {atitle}"
            asset_lines.append(f"- {detail}")

    injected_block = "\n".join(asset_lines) if asset_lines else "- none"

    return (
        f"task_id: {task_id}\n"
        f"title: {title}\n"
        f"prompt: {prompt_body}\n"
        f"previous_failure_summary: {previous_failure_summary}\n"
        f"injected_assets:\n{injected_block}\n"
    )


def build_cli_argv(mode: str, compact_prompt: str, cli_bin: str | None, model: str | None) -> list[str]:
    if mode == "codex":
        binary = cli_bin or "codex"
        argv = [binary, "exec"]
        if model:
            argv.extend(["--model", model])
        argv.append(compact_prompt)
        return argv
    if mode == "claude":
        binary = cli_bin or "claude"
        argv = [binary, "-p", compact_prompt]
        if model:
            argv.extend(["--model", model])
        return argv
    if mode == "gemini":
        binary = cli_bin or "gemini"
        argv = [binary, "-p", compact_prompt]
        if model:
            argv.extend(["--model", model])
        return argv
    raise ValueError(f"unsupported mode: {mode}")


def extract_json_telemetry(stdout: str) -> dict[str, Any]:
    for candidate in (stdout.strip(),):
        if candidate.startswith("{") and candidate.endswith("}"):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
    lines = [ln.strip() for ln in stdout.splitlines() if ln.strip()]
    for ln in reversed(lines):
        if ln.startswith("{") and ln.endswith("}"):
            try:
                parsed = json.loads(ln)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
    return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ar-swe worker adapter (stdlib only)")
    parser.add_argument(
        "--mode",
        required=True,
        choices=["dry-run", "codex", "claude", "gemini"],
        help="Execution backend mode",
    )
    parser.add_argument("--cli-bin", default=None, help="Optional override path/name for CLI binary")
    parser.add_argument("--model", default=None, help="Optional model identifier")
    parser.add_argument("--timeout", type=int, default=300, help="Subprocess timeout in seconds")
    args = parser.parse_args(argv)

    request_file = os.environ.get("AR_SWE_REQUEST_FILE", "").strip()
    workdir = os.environ.get("AR_SWE_WORKDIR", "").strip()
    if not request_file:
        print("missing AR_SWE_REQUEST_FILE environment variable", file=sys.stderr)
        return 2
    if not workdir or not pathlib.Path(workdir).is_dir():
        print(f"invalid or missing AR_SWE_WORKDIR directory: {workdir!r}", file=sys.stderr)
        return 2

    try:
        req = load_request(request_file)
    except Exception as exc:
        print(f"invalid worker request: {exc}", file=sys.stderr)
        return 2

    compact_prompt = build_compact_prompt(req)
    work_item = req["work_item"]
    task_id = str(work_item["id"])
    asset_count = len(req.get("injected_assets") or [])

    if args.mode == "dry-run":
        payload = {
            "mode": "dry-run",
            "task_id": task_id,
            "run_id": req["run_id"],
            "attempt": req["attempt"],
            "workdir": workdir,
            "injected_asset_count": asset_count,
            "prompt_chars": len(compact_prompt),
            "patch_summary": f"dry-run validated {task_id} (attempt {req['attempt']}, {asset_count} assets, 0 mutations)",
            "model_id": args.model or "local-vllm",
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "fallback_triggered": False,
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    cli_argv = build_cli_argv(args.mode, compact_prompt, args.cli_bin, args.model)
    try:
        proc = subprocess.run(
            cli_argv,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=max(1, args.timeout),
            check=False,
        )
    except FileNotFoundError:
        print(f"worker CLI binary not found: {cli_argv[0]}", file=sys.stderr)
        return 127
    except subprocess.TimeoutExpired:
        print(f"worker CLI {cli_argv[0]} timed out after {args.timeout}s", file=sys.stderr)
        return 124

    if proc.returncode != 0:
        err_out = (proc.stderr or proc.stdout or "").strip()
        if err_out:
            print(err_out, file=sys.stderr)
        return proc.returncode

    telemetry = extract_json_telemetry(proc.stdout or "")
    summary = str(telemetry.get("patch_summary", "")).strip()
    if not summary:
        first_lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()][:3]
        summary = " | ".join(first_lines)[:280] if first_lines else f"{args.mode} completed {task_id}"

    default_model_map = {
        "codex": "codex-mini",
        "claude": "claude-sonnet-4",
        "gemini": "gemini-2.5-pro",
    }
    model_id = str(telemetry.get("model_id") or args.model or default_model_map[args.mode]).strip()
    output = {
        "patch_summary": summary,
        "model_id": model_id,
        "input_tokens": int(telemetry.get("input_tokens") or 0),
        "cached_input_tokens": int(telemetry.get("cached_input_tokens") or 0),
        "output_tokens": int(telemetry.get("output_tokens") or 0),
        "fallback_triggered": bool(telemetry.get("fallback_triggered", False)),
        "fallback_model": str(telemetry.get("fallback_model") or "").strip(),
    }
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
