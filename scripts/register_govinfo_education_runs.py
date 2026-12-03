"""Register checked AgentArts console results and their 2025 GovInfo text in one local project."""

import argparse
import base64
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

import search_govinfo as search

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController

ARCHIVE = "https://www.govinfo.gov/bulkdata/CFR/2025/title-34/CFR-2025-title34-vol1.xml"
CONSOLE = ("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/agent-center/app-flow/flow"
           "?id=b90816a9-9f5a-45e6-a885-0ef3023a6526&tabId=")
SLOTS = [("payroll", "adaptive"), ("payroll", "fixed"), ("payroll_missing", "adaptive")]


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def check_runs(archive, runs):
    sections = search.volume_sections(archive)
    origin = sha256(archive).hexdigest()
    if [(run["result"]["case"], run["result"]["arm"]) for run in runs] != SLOTS:
        raise ValueError("Use the positive paired results and the missing-source result in protocol order.")
    question = runs[0]["result"]["question"]
    rank = search.lexical.retrieve(question, search.build_search_index(sections), "bm25")
    lead = rank[0]
    trace = search.follow_first_citation(lead, sections)
    expected = trace["record"]
    quote = expected["paragraphs"][0]["text"]
    for run, (case, _) in zip(runs, SLOTS, strict=True):
        result = run["result"]
        observation = result["observation"]
        decision = result["decision"]
        positive = case == "payroll"
        if (result["archive_sha256"] != origin or result["archive_url"] != ARCHIVE or result["question"] != question
                or observation["section"] != lead or observation["quote"] != trace["paragraph"]["text"]
                or observation["reference"] != trace["target"] or observation["available"] is not positive
                or decision["based_on"] != observation["id"]
                or len(run["tokens"]) != 2 or any(type(n) is not int or n <= 0 for n in run["tokens"])):
            raise ValueError("Archive, first observation or decision linkage differs from the verified input.")
        if positive:
            linked = result["evidence"]
            if (decision["action"] != "read_reference" or decision["target"] != expected["section"]
                    or result["status"] != "completed" or result["followup_reads"] != 1
                    or linked["section"] != expected["section"] or linked["p"] != 1 or linked["paragraph"] != quote
                    or result["minimum_advance_days"] != 30):
                raise ValueError("The completed result must return the actual assigned section and paragraph.")
        elif (decision["action"] != "wait" or decision["target"] is not None
              or result["status"] != "waiting" or result["followup_reads"] != 0 or "evidence" in result):
            raise ValueError("The withheld-source case must wait without citing an unavailable paragraph.")
    return sections, question, expected, origin


def register(xml, receipt_file, root):
    runs = json.loads(receipt_file.read_bytes())["runs"]
    sections, question, expected, origin = check_runs(xml.read_bytes(), runs)
    sheet = io.StringIO()
    writer = csv.writer(sheet, lineterminator="\n")
    writer.writerow(["section", "part", "paragraph_count"])
    for section, (_, node) in sections.items():
        writer.writerow([section, section.split()[1].split(".")[0].split("-")[0],
                         len(node.findall("P"))])
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "education-sections.csv",
            "dataset_label": "GovInfo 2025 CFR Title 34 Volume 1",
            "source_url": ARCHIVE, "license_note": "Published CFR. Section XML metadata and excerpts.",
            "sample_unit": "One SECTION element in the annual edition.", "group_columns": ["part"],
            "key_columns": ["section"], "numeric_columns": ["paragraph_count"], "target_column": None,
            "target_unit": None, "missing_tokens": [""], "delimiter": ",",
            "provenance": {"origin_sha256": origin, "description": "Direct P element counts per archived SECTION."}}
    manager = LocalWorkbench(root)
    created = manager.create({"request_id": "education-intake", "goal": question, "max_tool_calls": 2,
                              "budget_ref": "local:govinfo-education",
                              "input": {"file_name": spec["file"], "csv_base64": encode(sheet.getvalue().encode()),
                                        "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    state = project.status()
    if not state["actions"]:
        ProjectController(project.root).advance(request_id="education-archive-audit",
                                                expected_state_version=state["state_version"])
    task = project.evidence_task()
    request_path = root / "education-evidence-request.json"
    source_lines = "\n".join(json.dumps(run, ensure_ascii=False, sort_keys=True) for run in runs) + "\n"
    console_bytes = encode(source_lines.encode())
    if request_path.is_file():
        body = json.loads(request_path.read_bytes())
        if body["sources"][1]["bytes_base64"] != console_bytes:
            raise ValueError("The saved request uses a different set of console results.")
    else:
        source = expected["section"] + " " + expected["title"] + "\n" + expected["paragraphs"][0]["text"] + "\n"
        body = {"request_id": "education-register-console", "project_id": created["project_id"],
                "expected_state_version": task["state_version"], "task_ref": task["task_ref"],
                "contributor": {"role": "operator_assistant", "label": "Verified GovInfo excerpts and AgentArts console outcomes"},
                "sources": [
                    {"id": "education-notice-archive", "file_name": "education-notice-archive.txt",
                     "bytes_base64": encode(source.encode()), "url": ARCHIVE, "media_type": "text/plain",
                     "license_note": "Official annual GovInfo text. Whitespace normalized from SECTION/P."},
                    {"id": "education-console-runs", "file_name": "education-console-runs.txt",
                     "bytes_base64": console_bytes, "url": CONSOLE, "media_type": "text/plain",
                     "license_note": "Project operator excerpts of final AgentArts console results and measured usage."}],
                "selections": [
                    {"id": "education-notice-paragraph", "source_id": "education-notice-archive",
                     "locator": {"kind": "text_lines", "value": "2"},
                     "claim": "The annual archive section § 32.3 states at least 30 days of advance notice."},
                    {"id": "education-cloud-adaptive", "source_id": "education-console-runs",
                     "locator": {"kind": "text_lines", "value": "1"},
                     "claim": "The adaptive arm opened the cited § 32.3 source."},
                    {"id": "education-cloud-fixed", "source_id": "education-console-runs",
                     "locator": {"kind": "text_lines", "value": "2"},
                     "claim": "The fixed arm also opened the cited § 32.3 source."},
                    {"id": "education-cloud-wait", "source_id": "education-console-runs",
                     "locator": {"kind": "text_lines", "value": "3"},
                     "claim": "The run with the target withheld waited without making a follow-up read."}],
                "remaining_questions": []}
        with request_path.open("x", encoding="utf-8") as out:
            json.dump(body, out, ensure_ascii=False)
    registration = manager.register_evidence(body)
    settled = project.status()
    replay = manager.register_evidence(body)
    if not replay["replayed"] or settled != project.status():
        raise ValueError("Replaying the source upload must preserve the saved state.")
    return {"project_id": created["project_id"], "project_path": str(project.root),
            "registration": registration["registration"], "replay": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(register(args.xml, args.receipts, args.root), ensure_ascii=False, indent=2))
