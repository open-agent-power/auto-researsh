"""Seed the public GovInfo excerpts in an isolated OKS base and resolve a live follow-up."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import search_govinfo as search


def materialize(path, text):
    if path.is_file():
        if path.read_text(encoding="utf-8") != text:
            raise ValueError(f"Existing OKS entry differs: {path.name}")
        return
    with path.open("x", encoding="utf-8", newline="\n") as out:
        out.write(text)


def recall(kb, query):
    call = subprocess.run(["oks", "recall", query, "--search-backend", "native", "--goal", "none",
                           "--limit", "5", "--format", "json"],
                          cwd=kb, env={**os.environ, "OKS_ROOT": str(kb), "PYTHONUTF8": "1"},
                          capture_output=True, encoding="utf-8", timeout=20, check=True)
    return json.loads(call.stdout)


def exact(response, expected, query):
    for hit in response["episodic"]:
        if hit["source_path"].replace("\\", "/") == expected and query.casefold() in hit["snippet"].casefold():
            return hit
    raise ValueError(f"OKS did not recall the scoped source {expected}")


def run(xml, kb, receipt):
    archived = xml.read_bytes()
    sections = search.volume_sections(archived)
    result = json.loads(receipt.read_bytes())["runs"][0]["result"]
    if sha256(archived).hexdigest() != result["archive_sha256"]:
        raise ValueError("Use the exact annual XML bound to the console result.")
    first_section = result["observation"]["section"]
    trace = search.follow_first_citation(first_section, sections)
    if (trace["target"] != result["decision"]["target"]
            or trace["paragraph"]["text"] != result["observation"]["quote"]
            or trace["record"]["paragraphs"][0]["text"] != result["evidence"]["paragraph"]):
        raise ValueError("The decision reference must match the real opening paragraph.")
    paths = {}
    for section in (first_section, trace["target"], "§ 31.3"):
        source = search.read_section(section, sections)
        name = "raw/section-" + section[2:].replace(".", "-") + ".md"
        heading = f"# {section} {source['title']}"
        quote = source["paragraphs"][0]["text"]
        materialize(kb / name, f"{heading}\n\n{quote}\n")
        paths[section] = (name, heading)

    folder = kb / "wiki" / "legal" / "strategies"
    folder.mkdir(parents=True, exist_ok=True)
    materialize(folder / "govinfo-follow-reference.md", """---
title: GovInfo follow reference for payroll pre-offset notice
type: strategy
area: legal
status: provisional
source_type: auto
created: "2026-11-22"
---
Review the first scoped source and use govinfo-follow-reference to open the
single cited paragraph when available. Keep the original location and respect
the scope of payroll overpayment. Wait when the exact notice text is absent.
""")
    first = recall(kb, first_section + " employee response payroll")
    lead = exact(first, *paths[first_section])
    second = recall(kb, trace["target"] + " GovInfo follow reference payroll pre-offset notice")
    evidence = exact(second, *paths[trace["target"]])
    recipe = next(hit for hit in second["knowledge"]
                  if "govinfo-follow-reference" in hit.get("body_preview", ""))
    return {"retrieval": "oks-native-live-local", "archive_sha256": result["archive_sha256"],
            "first_hit": lead, "observation_id": result["observation"]["id"],
            "requested_reference": trace["target"], "target_hit": evidence, "recipe_hit": recipe,
            "paragraph": trace["record"]["paragraphs"][0], "literal_match_to_agentarts": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--kb", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(run(args.xml, args.kb.resolve(), args.receipts), ensure_ascii=False, indent=2))
