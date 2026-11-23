"""Register the real GovInfo model decisions and both arms' evidence in a local project."""

import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

from register_govinfo_education_runs import encode, LocalWorkbench, ProjectController, search
from run_govinfo_followup_decisions import read_json, save_json


def make_table(rows):
    sheet = io.StringIO()
    writer = csv.writer(sheet, lineterminator="\n")
    writer.writerow(["case", "kind", "fixed_correct", "agent_correct", "fixed_reads", "agent_reads"])
    for row in rows:
        kind = "withheld" if row["case"].endswith("-withheld") else "lookup"
        writer.writerow([row["case"], kind, int(row["fixed"]["success"]), int(row["agent"]["success"]),
                         row["fixed"]["reads"], row["agent"]["reads"]])
    return sheet.getvalue()


def bundle(rows, sections, url):
    selections = []
    source_lines = []
    decision_lines = []
    for i, row in enumerate(rows, 1):
        observed = row["initial"]
        read_sections = dict.fromkeys(
            [observed["section"]] + [row[arm]["evidence"]["section"] for arm in ("fixed", "agent")
                                     if row[arm].get("evidence") is not None])
        for number, section in enumerate(read_sections, 1):
            opened = search.read_section(section, sections)
            saved = observed if section == observed["section"] else next(
                row[arm]["evidence"] for arm in ("fixed", "agent")
                if (row[arm].get("evidence") or {}).get("section") == section
            )
            if opened != saved:
                raise ValueError(f"Read evidence differs from the archive: {row['case']}, {section}")
            source_lines.append(f"{row['case']} | {section} | {opened['title']}")
            start = len(source_lines) + 1
            source_lines.extend(f"¶{part['p']} {part['text']}" for part in opened["paragraphs"])
            end = len(source_lines)
            if start <= end:
                selections.append({"id": f"original-{i}-{number}", "source_id": "govinfo-originals",
                                   "locator": {"kind": "text_lines", "value": f"{start}-{end}"},
                                   "claim": f"{row['case']} 实际读取的 {section}，标明年度原件节号及段落。"})
        decision_lines.append(json.dumps({
            "case": row["case"], "initial": observed["section"], "expected": row["expected"],
            "target_paragraph": row["paragraph"],
            **{arm: {k: v for k, v in row[arm].items() if k != "evidence"} for arm in ("fixed", "agent")},
        }, ensure_ascii=False))
        selections.append({"id": f"decision-{i}", "source_id": "govinfo-decisions",
                           "locator": {"kind": "text_lines", "value": str(i)},
                           "claim": f"{row['case']} 的两臂原决定、证据读取次数和先定判据结果。"})
    sources = [
        {"id": "govinfo-originals", "file_name": "govinfo-originals.txt",
         "bytes_base64": encode(("\n".join(source_lines) + "\n").encode()),
         "url": url, "media_type": "text/plain",
         "license_note": "Official annual GovInfo text. SECTION/P whitespace normalized; section and paragraph labels retained."},
        {"id": "govinfo-decisions", "file_name": "govinfo-decisions.txt",
         "bytes_base64": encode(("\n".join(decision_lines) + "\n").encode()),
         "url": "local:govinfo-title2-evidence-decision", "media_type": "text/plain",
         "license_note": "Project-local evaluation decisions and receipts."},
    ]
    return sources, selections


def register(xml, result_path, design_path, root):
    archive = xml.read_bytes()
    results = read_json(result_path)
    design = read_json(design_path)
    origin = sha256(archive).hexdigest()
    if origin != design["archive_sha256"]:
        raise ValueError("GovInfo XML does not match the review design.")
    rows = results["cases"]
    url = design["source_url"]
    sources, selections = bundle(rows, search.volume_sections(archive), url)
    spec = {
        "schema_version": "tabular-quality-spec-v1", "file": "govinfo-decisions.csv",
        "dataset_label": "GovInfo 2025 Title 2 paired evidence decisions",
        "source_url": url, "license_note": "CFR annual edition with project-local comparison outcomes.",
        "sample_unit": "One paired development case; cases include prior diagnostics and an exact-source control.",
        "group_columns": ["kind"], "key_columns": ["case"], "numeric_columns": ["fixed_correct", "agent_correct",
                                                                            "fixed_reads", "agent_reads"],
        "target_column": None, "target_unit": None, "missing_tokens": [""], "delimiter": ",",
        "provenance": {"origin_sha256": sha256(result_path.read_bytes()).hexdigest(),
                       "description": f"Paired run outcomes scored against archived XML SHA-256 {origin}."},
    }
    manager = LocalWorkbench(root)
    created = manager.create({
        "request_id": "title2-followup-intake",
        "goal": "比较首份法规原文之后，Agent 与固定流程的一次后续行动能取得什么证据。",
        "max_tool_calls": 2, "budget_ref": "local:govinfo-title2-followup",
        "input": {"file_name": spec["file"], "csv_base64": encode(make_table(rows).encode()),
                  "spec_base64": encode(json.dumps(spec).encode())},
    })
    project, _ = manager.binding()
    controller = ProjectController(project.root)
    state = project.status()
    if not state["actions"]:
        controller.advance(request_id="title2-followup-audit", expected_state_version=state["state_version"])
    body_path = root / "title2-followup-evidence.json"
    task = project.evidence_task()
    if body_path.is_file():
        body = read_json(body_path)
        if sources != body["sources"] or selections != body["selections"]:
            raise ValueError("Evidence differs from the source upload preserved for this request.")
    else:
        body = {"request_id": "title2-followup-evidence", "project_id": created["project_id"],
                "expected_state_version": task["state_version"], "task_ref": task["task_ref"],
                "contributor": {"role": "operator_assistant", "label": "GovInfo Title 2 original text and decisions"},
                "sources": sources, "selections": selections, "remaining_questions": []}
        save_json(body_path, body)
    registration = manager.register_evidence(body)
    after_registration = project.status()
    if not manager.register_evidence(body)["replayed"] or after_registration != project.status():
        raise RuntimeError("The saved evidence registration did not replay.")
    request_path = root / "title2-followup-read.json"
    if request_path.is_file():
        request = read_json(request_path)
    else:
        recipe_path = Path(__file__).resolve().parents[1] / "examples/research-recipes/tabular-source-first.json"
        request = {"request_id": "title2-followup-read", "expected_state_version": after_registration["state_version"],
                   "recipe": read_json(recipe_path)}
        save_json(request_path, request)
    result = controller.advance_recipe(**request)
    after_read = project.status()
    if (result["status"] != "completed" or controller.advance_recipe(**request)["status"] != "completed"
            or project.status() != after_read or len(after_read["evidence_actions"]) != 1):
        raise RuntimeError("Evidence read did not complete and replay exactly once.")
    return {"project_id": created["project_id"], "project_path": str(project.root),
            "registration": registration["registration"], "evidence_reads": 1, "replays": 2}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("xml", "results", "design", "root"):
        parser.add_argument("--" + argument, type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(register(args.xml, args.results, args.design, args.root), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
