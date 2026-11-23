"""Recall real GovInfo provenance and approved recipes from OKS, then run the same workbench grant."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import shutil

from recall_govinfo_education import materialize
from run_oks_govinfo_demo import exact_evidence, recall, GROUP_FIRST, SOURCE_FIRST
from search_govinfo import read_section, volume_sections
from workbench_evidence_requests import Workbench, encode, save, selection, source


ARCHIVE = "https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml"
ARCHIVE_SHA = "21fee0a14def642be08efa12d6a35dc3fb36bd606c73379b9b2600f5fda3e897"
SECTION = "§ 19.01"
QUESTION = "Is § 19.01 marked Reserved in the 2025 GovInfo CFR Title 17 Volume 1 XML?"
METHODS = ["data.tabular-quality-audit", "data.grouped-quality-profile", "research.source-selection"]


def seed(xml, kb):
    raw = xml.read_bytes()
    if sha256(raw).hexdigest() != ARCHIVE_SHA:
        raise ValueError("Use the pinned GovInfo XML bytes.")
    sections = volume_sections(raw)
    exact = read_section(SECTION, sections)
    if exact["title"] != "[Reserved]":
        raise ValueError("The pinned section heading differs.")
    original = f"# {SECTION} {exact['title']}\n"
    filename = "raw/section-19-01.md"
    materialize(kb / filename, original)
    materialize(kb / "govinfo-sources.json", json.dumps({filename: {"section": SECTION, "heading": exact["title"],
                 "source_sha256": sha256(original.encode()).hexdigest(), "source_url": ARCHIVE,
                 "document_id": "govinfo-title17-19-01"}}, indent=2) + "\n")
    folder = kb / "wiki" / "legal" / "strategies"
    folder.mkdir(parents=True, exist_ok=True)
    for recipe, title, use in ((SOURCE_FIRST, "GovInfo reserved source evidence", "Open the exact original section for reserved XML evidence."),
                               (GROUP_FIRST, "GovInfo marker audit and section grouping", "Count the frozen volume's observed markers by group.")):
        materialize(folder / (recipe + ".md"), f'''---
title: {title}
type: strategy
area: legal
status: provisional
source_type: auto
created: "2026-11-23"
---
Allowed GovInfo reserved XML marker audit recipe {recipe}. {use}
''')
    buffer = StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["section", "section_family", "paragraph_count", "table_count"])
    for section, (_, node) in sections.items():
        writer.writerow([section, section.split(".", 1)[0], len(node.findall("P")), len(node.findall("GPOTABLE"))])
    name = "section-metadata.csv"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": name, "dataset_label": "2025 GovInfo Title 17 volume 1 section metadata",
            "source_url": ARCHIVE, "license_note": "GovInfo annual public CFR XML. Counts describe the original XML structure.",
            "sample_unit": "One SECTION element in the pinned annual XML.", "group_columns": ["section_family"],
            "key_columns": ["section"], "numeric_columns": ["paragraph_count", "table_count"], "target_column": None,
            "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": ARCHIVE_SHA, "description": "Section heading and direct paragraph/table counts."}}
    return len(sections), {"file_name": name, "csv_base64": encode(buffer.getvalue().encode()), "spec_base64": encode(json.dumps(spec).encode())}


def run(xml, kb, output, workbench):
    executable = shutil.which("oks")
    if not executable:
        raise ValueError("Install the pinned OKS CLI and add it to PATH.")
    output.mkdir(parents=True)
    rows, frozen_input = seed(xml, kb)
    result = recall(executable, kb, SECTION)
    evidence, raw = exact_evidence(kb, result, SECTION)
    recipes = {name: next((hit["uri"] for hit in result["knowledge"] if name in hit.get("body_preview", "")), None)
               for name in (SOURCE_FIRST, GROUP_FIRST)}
    if not evidence or not all(recipes.values()) or rows != 757:
        raise ValueError("OKS must recall the exact pinned heading and both approved recipe references.")
    save(output / "oks-recall.json", {"source_archive_sha256": ARCHIVE_SHA, "raw": result, "evidence": evidence, "recipes": recipes})
    attachment = {"sources": [source("govinfo-original-heading", evidence["file"], raw, ARCHIVE,
                  "Official 2025 GovInfo CFR title 17 volume 1, § 19.01 heading projection with normalized whitespace.")],
                  "selections": [selection("govinfo-reserved-heading", "govinfo-original-heading", 1, 1,
                                             "The original section heading supplies its reserved marker.")], "remaining_questions": []}
    expected = {"fixed": METHODS[:2], "adaptive": [METHODS[0], METHODS[2]], "withheld": METHODS[:1]}
    arms = {}
    for arm in expected:
        created = workbench.post("create", {"request_id": "oks-create-" + arm, "goal": QUESTION, "max_tool_calls": 2,
                                            "budget_ref": "local:oks-title17-workbench-demo", "input": frozen_input})
        current = workbench.get("/api/project")
        if current["id"] != created["project_id"]:
            raise ValueError("The active project must match the original OKS intake.")
        body = {"request_id": "oks-run-" + arm, "project_id": current["id"], "expected_state_version": current["state_version"],
                "question": QUESTION, "mode": "fixed" if arm == "fixed" else "adaptive", "max_actions": 2,
                "allowed_methods": METHODS, "source_receipt_sha256s": [],
                "knowledge_scope": {"document_id": None, "source_sha256": evidence["source_sha256"]}}
        if arm != "withheld":
            body["evidence"] = attachment
        save(output / (arm + "-request.json"), body)
        response = workbench.post("recipe-batch", body)
        save(output / (arm + "-response.json"), response)
        batch = response["batch"]
        if [step["method_id"] for step in batch["steps"] if step["status"] == "completed"] != expected[arm]:
            raise ValueError(f"Unexpected completed actions for {arm}.")
        replay = workbench.post("recipe-batch-resume", {key: body[key] for key in ("request_id", "project_id")})
        if replay != {**response, "replayed": True}:
            raise ValueError(f"Original {arm} request changed on replay.")
        arms[arm] = {"batch": batch, "project_id": current["id"], "request_id": body["request_id"]}
    fixed, adaptive, withheld = (arms[arm]["batch"] for arm in expected)
    if (not fixed["comparison_sha256"] or fixed["comparison_sha256"] != adaptive["comparison_sha256"]
            or withheld["stop"]["code"] != "MISSING_EVIDENCE" or withheld["usage"]["evidence_reads"] != 0
            or not any(hit["quote"].strip() == evidence["quote"] for hit in adaptive["knowledge"]["evidence"])):
        raise ValueError("The original evidence, shared comparison, or held-out stop differs.")
    summary = {"indexed_sections": rows, "source": evidence, "recipe_uris": recipes, "comparison_sha256": fixed["comparison_sha256"],
               "arms": {name: {"project_id": value["project_id"], "request_id": value["request_id"], "methods": expected[name],
                               "usage": value["batch"]["usage"], "stop": value["batch"]["stop"]} for name, value in arms.items()}}
    save(output / "verified.json", summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("xml", "kb", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    run(args.xml, args.kb.resolve(), args.output, Workbench(args.port))
