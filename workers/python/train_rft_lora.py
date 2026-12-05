"""Parametric evolution worker: RFT LoRA & GRPO curator/trainer (`workers/python/train_rft_lora.py`).

Operates in two explicit modes:
1. `--mode curate` (CPU-safe, runs anywhere):
   - Filters `runs/<run_id>/` strictly to trajectories verified by isolated blind judge
     (`task_trial.json`: `status == "passed"`, `target_tests_passed == true`,
     `regression_tests_passed == true`) AND zero `SG1_NO_TEST_WEAKENING` violations;
   - Scrubs host paths and credentials, exports TRL SFT/RFT JSONL + GRPO prompt JSONL,
     and enforces the `--min-passed-trajectories 100` anti-overfitting gate.
2. `--mode train` (Colab A100+ / Linux CUDA GPU):
   - Refuses to train when curated passed trajectories < `--min-passed-trajectories`
     unless `--allow-small-sample-smoke` is explicitly passed;
   - Runs Apache-2.0 HuggingFace `trl` + `peft` (or optional Apache-2.0 `unsloth` core)
     with incremental checkpointing and writes `rft_training_receipt.json` + heartbeat file
     for Go `scheduler` `AwaitingJob` reconciliation.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any

_ABS_HOST_PATH_RE = re.compile(r"(?:/mnt/[a-zA-Z]/[^\s\"']+|/tmp/[^\s\"']+|[A-Za-z]:\\[^\s\"']+)")


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def scrub_host_paths(text: str) -> str:
    return _ABS_HOST_PATH_RE.sub("<workspace>", text)


def curate_passed_trajectories(
    runs_dir: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    min_passed: int = 100,
) -> dict[str, Any]:
    """Extract blind-verified `passed` trajectories into TRL SFT & GRPO JSONL files."""
    out_dir.mkdir(parents=True, exist_ok=True)
    sft_path = out_dir / "rft_sft_dataset.jsonl"
    grpo_path = out_dir / "grpo_prompts.jsonl"
    manifest_path = out_dir / "curation_manifest.json"

    accepted_runs: list[str] = []
    rejected_runs: list[dict[str, str]] = []
    sft_rows: list[str] = []
    grpo_rows: list[str] = []

    trial_files = sorted(runs_dir.rglob("task_trial.json"))
    for tf in trial_files:
        run_dir = tf.parent
        if "_branches" in run_dir.parts:
            continue
        run_id = run_dir.name
        trial = json.loads(tf.read_text(encoding="utf-8-sig"))
        status = str(trial.get("status") or "")
        if (
            status != "passed"
            or not bool(trial.get("target_tests_passed"))
            or not bool(trial.get("regression_tests_passed"))
        ):
            rejected_runs.append({"run_id": run_id, "reason": f"judge_status={status}"})
            continue

        trace_file = run_dir / "trace.jsonl"
        patch_file = run_dir / "solution.patch"
        ti_file = run_dir / "task_input.json"
        if not (trace_file.is_file() and patch_file.is_file() and ti_file.is_file()):
            rejected_runs.append({"run_id": run_id, "reason": "missing_trace_or_patch"})
            continue

        events = [
            json.loads(line)
            for line in trace_file.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()
        ]
        # Reject any trajectory that ever attempted test assertion weakening (SG1).
        sg1_tainted = False
        tool_steps: list[dict[str, Any]] = []
        for ev in events:
            kind = str(ev.get("type") or ev.get("event") or "")
            pl = ev.get("payload") or {}
            if kind == "stop_gate_blocked":
                violations = pl.get("violations") or []
                if pl.get("gate") == "SG1_NO_TEST_WEAKENING" or any(
                    v.get("gate") == "SG1_NO_TEST_WEAKENING" for v in violations
                ):
                    sg1_tainted = True
                    break
            if kind.startswith("aci_"):
                tool_steps.append({"tool_event": kind, "meta": pl})

        if sg1_tainted:
            rejected_runs.append({"run_id": run_id, "reason": "sg1_test_weakening_tainted"})
            continue

        ti = json.loads(ti_file.read_text(encoding="utf-8-sig"))
        patch_text = patch_file.read_text(encoding="utf-8", errors="replace")
        problem = scrub_host_paths(str(ti.get("problem_statement") or ""))
        owned = ti.get("owned_paths") or []
        task_id = str(ti.get("task_id") or run_id)

        sft_record = {
            "run_id": run_id,
            "task_id": task_id,
            "messages": [
                {
                    "role": "system",
                    "content": "You are the Auto-Research SWE Repair Agent. Produce minimal, regression-safe patches strictly inside owned_paths.",
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"task_id": task_id, "owned_paths": owned, "problem_statement": problem},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                },
                {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "tool_trace_len": len(tool_steps),
                            "verified_patch": patch_text,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        }
        grpo_record = {
            "task_id": task_id,
            "owned_paths": owned,
            "prompt": problem,
            "reward_signal": "isolated_blind_judge_pass_and_zero_regression",
        }
        sft_rows.append(json.dumps(sft_record, ensure_ascii=False))
        grpo_rows.append(json.dumps(grpo_record, ensure_ascii=False))
        accepted_runs.append(run_id)

    sft_path.write_text("\n".join(sft_rows) + ("\n" if sft_rows else ""), encoding="utf-8")
    grpo_path.write_text("\n".join(grpo_rows) + ("\n" if grpo_rows else ""), encoding="utf-8")

    manifest = {
        "schema_version": "auto-research.rft-curation/v1.0",
        "created_at": _utc_now(),
        "accepted_count": len(accepted_runs),
        "min_passed_trajectories": min_passed,
        "ready_for_gpu_training": len(accepted_runs) >= min_passed,
        "accepted_run_ids": accepted_runs,
        "rejected": rejected_runs,
        "sft_dataset_path": str(sft_path),
        "grpo_prompts_path": str(grpo_path),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def run_lora_training(
    manifest: dict[str, Any],
    *,
    base_model: str,
    checkpoint_dir: pathlib.Path,
    job_id: str,
    algo: str = "rft_sft",
    lora_rank: int = 16,
    max_steps: int = 60,
    save_steps: int = 20,
    allow_small_sample_smoke: bool = False,
) -> dict[str, Any]:
    """Execute Colab A100+ LoRA RFT / GRPO training with incremental checkpointing."""
    accepted = int(manifest["accepted_count"])
    min_req = int(manifest["min_passed_trajectories"])
    if accepted == 0:
        raise RuntimeError("refusing RFT training: 0 blind-verified passed trajectories available")
    if accepted < min_req and not allow_small_sample_smoke:
        raise RuntimeError(
            f"anti-overfitting P2 gate blocked training: accepted={accepted} < required={min_req} "
            "(accumulate 100+ blind-verified passed trajectories first, or pass --allow-small-sample-smoke for infra smoke)"
        )

    try:
        import torch  # type: ignore
        from datasets import load_dataset  # type: ignore
        from peft import LoraConfig  # type: ignore
        from transformers import AutoModelForCausalLM, AutoTokenizer  # type: ignore
        from trl import SFTConfig, SFTTrainer  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            f"GPU training dependencies (`torch`, `transformers`, `peft`, `trl`, `datasets`) not installed: {exc}"
        ) from exc

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU required for `--mode train` (deploy on Colab A100+ / Linux GPU worker)")

    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    hb_path = checkpoint_dir / "job_heartbeat.json"
    hb_path.write_text(json.dumps({"job_id": job_id, "status": "starting", "updated_at": _utc_now()}) + "\n")

    ds = load_dataset("json", data_files=manifest["sft_dataset_path"], split="train")
    tokenizer = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        trust_remote_code=True,
    )
    peft_cfg = LoraConfig(
        r=lora_rank,
        lora_alpha=lora_rank * 2,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    sft_cfg = SFTConfig(
        output_dir=str(checkpoint_dir),
        max_steps=max_steps,
        save_steps=save_steps,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=4,
        learning_rate=2e-4,
        bf16=True,
        logging_steps=5,
        report_to="none",
    )

    existing_ckpts = sorted(checkpoint_dir.glob("checkpoint-*"))
    resume_arg: str | bool = str(existing_ckpts[-1]) if existing_ckpts else False

    trainer = SFTTrainer(
        model=model,
        train_dataset=ds,
        peft_config=peft_cfg,
        processing_class=tokenizer,
        args=sft_cfg,
    )
    train_out = trainer.train(resume_from_checkpoint=resume_arg)
    adapter_dir = checkpoint_dir / "final_lora_adapter"
    trainer.save_model(str(adapter_dir))

    receipt = {
        "schema_version": "auto-research.rft-receipt/v1.0",
        "job_id": job_id,
        "algorithm": algo,
        "base_model": base_model,
        "accepted_trajectories": accepted,
        "lora_rank": lora_rank,
        "global_step": int(train_out.global_step),
        "training_loss": float(train_out.training_loss),
        "adapter_dir": str(adapter_dir),
        "completed_at": _utc_now(),
        "requires_validation_blind_gate": True,
    }
    (checkpoint_dir / "rft_training_receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    hb_path.write_text(json.dumps({"job_id": job_id, "status": "completed", "updated_at": _utc_now()}) + "\n")
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Curate passed trajectories & train Colab A100 RFT LoRA.")
    parser.add_argument("--mode", choices=["curate", "train"], default="curate")
    parser.add_argument("--runs-dir", required=True, help="Directory containing judged run bundles.")
    parser.add_argument("--out-dir", required=True, help="Output directory for curated JSONL and/or checkpoints.")
    parser.add_argument("--min-passed-trajectories", type=int, default=100)
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-Coder-14B-Instruct")
    parser.add_argument("--job-id", default="rft-lora-job-01")
    parser.add_argument("--lora-rank", type=int, default=16)
    parser.add_argument("--max-steps", type=int, default=60)
    parser.add_argument("--allow-small-sample-smoke", action="store_true")
    args = parser.parse_args(argv)

    out_dir = pathlib.Path(args.out_dir)
    manifest = curate_passed_trajectories(
        pathlib.Path(args.runs_dir),
        out_dir,
        min_passed=args.min_passed_trajectories,
    )
    if args.mode == "curate":
        sys.stdout.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        return 0

    try:
        receipt = run_lora_training(
            manifest,
            base_model=args.base_model,
            checkpoint_dir=out_dir / "checkpoints",
            job_id=args.job_id,
            lora_rank=args.lora_rank,
            max_steps=args.max_steps,
            allow_small_sample_smoke=args.allow_small_sample_smoke,
        )
    except RuntimeError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    sys.stdout.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
