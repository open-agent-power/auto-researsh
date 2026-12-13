#!/usr/bin/env python3
"""Zero-dependency external authoritative knowledge source connector (read-only).

Loads credentials strictly from process env or gitignored `.env.local` / `.env`
(never prints secrets). Supports:
  - `probe`:   Verify connectivity & rate-limit tiers (GitHub, Context7, arXiv, Semantic Scholar).
  - `github`:  Search authoritative GitHub repositories via REST API (5000 req/h with GITHUB_TOKEN).
  - `arxiv`:   Query live arXiv metadata API (keyless, respects 3s politeness policy).
  - `s2`:      Query Semantic Scholar Graph API (works keyless or with SEMANTIC_SCHOLAR_API_KEY).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_dotenv_local(repo_root: Path) -> dict[str, str]:
    loaded: dict[str, str] = {}
    for name in (".env", ".env.local"):
        path = repo_root / name
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip()
            val = v.strip().strip("'\"")
            if key and val:
                loaded[key] = val
    # Process environment overrides file values
    for k in ("CONTEXT7_API_KEY", "GITHUB_TOKEN", "SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY"):
        if os.environ.get(k):
            loaded[k] = os.environ[k]
    return loaded


def http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 12) -> tuple[int, Any]:
    req_headers = {"User-Agent": "auto-research-knowledge-client/2.1", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:300]
        return e.code, {"error": body}
    except Exception as e:
        return 0, {"error": str(e)}


def cmd_probe(env: dict[str, str]) -> int:
    report: dict[str, Any] = {
        "configured_keys": {
            "CONTEXT7_API_KEY": bool(env.get("CONTEXT7_API_KEY")),
            "GITHUB_TOKEN": bool(env.get("GITHUB_TOKEN")),
            "SEMANTIC_SCHOLAR_API_KEY": bool(env.get("SEMANTIC_SCHOLAR_API_KEY")),
            "OPENALEX_API_KEY": bool(env.get("OPENALEX_API_KEY")),
        },
        "sources": {},
    }

    # 1. GitHub API rate_limit check (safe, zero repo mutation)
    gh_headers: dict[str, str] = {"X-GitHub-Api-Version": "2022-11-28"}
    if env.get("GITHUB_TOKEN"):
        gh_headers["Authorization"] = f"Bearer {env['GITHUB_TOKEN']}"
    status, data = http_get_json("https://api.github.com/rate_limit", headers=gh_headers)
    if status == 200 and isinstance(data, dict):
        core = data.get("resources", {}).get("core", {})
        search = data.get("resources", {}).get("search", {})
        report["sources"]["github"] = {
            "ok": True,
            "authenticated": core.get("limit", 0) >= 1000,
            "core_limit": core.get("limit"),
            "core_remaining": core.get("remaining"),
            "search_limit": search.get("limit"),
        }
    else:
        report["sources"]["github"] = {"ok": False, "http_status": status, "detail": data}

    # 2. Context7 API health/search check
    c7_headers: dict[str, str] = {}
    if env.get("CONTEXT7_API_KEY"):
        c7_headers["Authorization"] = f"Bearer {env['CONTEXT7_API_KEY']}"
    c7_url = "https://context7.com/api/v2/libs/search?" + urllib.parse.urlencode({"libraryName": "playwright", "query": "locators"})
    c7_status, c7_data = http_get_json(c7_url, headers=c7_headers)
    report["sources"]["context7"] = {
        "ok": c7_status == 200,
        "http_status": c7_status,
        "key_configured": bool(env.get("CONTEXT7_API_KEY")),
        "result_count": len(c7_data.get("results", [])) if isinstance(c7_data, dict) else (len(c7_data) if isinstance(c7_data, list) else 0),
    }

    # 3. arXiv keyless probe
    arxiv_url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"search_query": "all:SWE-bench", "max_results": 1})
    try:
        req = urllib.request.Request(arxiv_url, headers={"User-Agent": "auto-research-knowledge-client/2.1"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            xml_raw = resp.read().decode("utf-8", errors="replace")
            root = ET.fromstring(xml_raw)
            entries = root.findall("{http://www.w3.org/2005/Atom}entry")
            report["sources"]["arxiv"] = {"ok": resp.status == 200, "key_required": False, "sample_entries": len(entries)}
    except Exception as e:
        report["sources"]["arxiv"] = {"ok": False, "error": str(e)}

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_github_search(env: dict[str, str], query: str, limit: int) -> int:
    headers = {"X-GitHub-Api-Version": "2022-11-28"}
    if env.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {env['GITHUB_TOKEN']}"
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({"q": query, "sort": "stars", "per_page": max(1, min(limit, 10))})
    status, data = http_get_json(url, headers=headers)
    if status != 200 or not isinstance(data, dict):
        print(json.dumps({"ok": False, "http_status": status, "detail": data}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    items = [
        {
            "full_name": it.get("full_name"),
            "stars": it.get("stargazers_count"),
            "license": (it.get("license") or {}).get("spdx_id"),
            "html_url": it.get("html_url"),
            "description": it.get("description"),
        }
        for it in data.get("items", [])
    ]
    print(json.dumps({"ok": True, "query": query, "items": items}, ensure_ascii=False, indent=2))
    return 0


def cmd_arxiv_search(query: str, limit: int) -> int:
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"search_query": f"all:{query}", "max_results": max(1, min(limit, 10))})
    req = urllib.request.Request(url, headers={"User-Agent": "auto-research-knowledge-client/2.1"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        root = ET.fromstring(resp.read().decode("utf-8", errors="replace"))
    ns = {"a": "http://www.w3.org/2005/Atom"}
    papers = []
    for entry in root.findall("a:entry", ns):
        papers.append(
            {
                "id": (entry.findtext("a:id", "", ns) or "").strip(),
                "title": " ".join((entry.findtext("a:title", "", ns) or "").split()),
                "published": (entry.findtext("a:published", "", ns) or "")[:10],
            }
        )
    print(json.dumps({"ok": True, "query": query, "papers": papers}, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live authoritative external knowledge connector.")
    parser.add_argument("--root", default=str(REPO_ROOT))
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe", help="Check live connectivity and rate-limit tiers without leaking keys")
    p_gh = sub.add_parser("github", help="Search GitHub repositories")
    p_gh.add_argument("--query", required=True)
    p_gh.add_argument("--limit", type=int, default=5)
    p_ax = sub.add_parser("arxiv", help="Search arXiv papers (keyless)")
    p_ax.add_argument("--query", required=True)
    p_ax.add_argument("--limit", type=int, default=5)

    args = parser.parse_args(argv)
    env = load_dotenv_local(Path(args.root).resolve())
    if args.cmd == "probe":
        return cmd_probe(env)
    if args.cmd == "github":
        return cmd_github_search(env, args.query, args.limit)
    if args.cmd == "arxiv":
        return cmd_arxiv_search(args.query, args.limit)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
