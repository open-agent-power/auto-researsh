"""Resume the saved GPT Researcher citation error in an ordinary local Workbench project."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from run_gpt_researcher_local import QUERY, SOURCE, UPSTREAM, check_report, read_section, volume_sections
from workbench_evidence_requests import encode, request, save, selection, source
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


ARCHIVE = "https://www.govinfo.gov/app/details/CFR-2025-title23-vol1"
RECIPE = Path(__file__).resolve().parents[1] / "examples/research-recipes/cited-document-source-review.json"


def inspect_wait(run):
    withheld = run / "withheld-v3"
    checked = check_report(withheld)
    receipt = json.loads((withheld / "receipt.json").read_bytes())
    report = (withheld / "report.txt").read_bytes()
    outcome = json.loads(report)
    if (receipt["upstream_commit"] != UPSTREAM or receipt["withheld"] is not True
            or set(receipt["inputs"]) != {"450.326.txt"}
            or outcome != json.loads((withheld / "report.json").read_bytes())
            or checked != json.loads((withheld / "checked-report.json").read_bytes())
            or checked.get("reason") != "source_subject_mismatch"):
        raise ValueError("The preserved withheld run does not match the citation error.")
    excerpt = (withheld / "docs" / outcome["source"]).read_bytes()
    original = [
        source("original-report", "model-report.txt", report, "local:gpt-researcher-withheld-v3",
               "Original model output. It contains a rejected conclusion."),
        source("original-excerpt", outcome["source"], excerpt, ARCHIVE,
               "Excerpt supplied to GPT Researcher for this run. It is the adjacent program."),
        source("citation-audit", "citation-audit.txt", (withheld / "checked-report.json").read_bytes(),
               "local:gpt-researcher-withheld-v3-evidence-check", "Local citation audit of the saved model output."),
        source("run-receipt", "gpt-researcher-receipt.txt", (withheld / "receipt.json").read_bytes(),
               "local:gpt-researcher-withheld-v3-run-receipt", "Local model run with its admitted input receipts."),
    ]
    selected = [
        selection("rejected-report", "original-report", 1, len(report.splitlines()), "原模型将相邻项目的四年期限当作答案。"),
        selection("wrong-subject", "original-excerpt", 1, 2, "首证属于交通改善计划，不能回答原问题。"),
        selection("wait-decision", "citation-audit", 2, 6, "研究对象不符，待补原问题适用的原文。"),
    ]
    return checked, excerpt, original, selected


def inspect_followup(run, xml):
    raw = xml.read_bytes()
    if sha256(raw).hexdigest() != SOURCE:
        raise ValueError("The archived GovInfo volume differs from the fixed source.")
    followup = (run / "scoped-follow-up.json").read_bytes()
    saved = json.loads(followup)
    exact = read_section(saved["source"]["section"], volume_sections(raw))
    if saved["status"] != "opened" or saved["reads"] != 1 or exact != saved["source"] or exact["section"] != "§ 450.324":
        raise ValueError("The saved follow-up does not match the archive.")
    paragraph = exact["paragraphs"][2]
    if paragraph["p"] != 3 or not re.search(r"\bat least every 5 years in attainment areas\b", paragraph["text"]):
        raise ValueError("The archived paragraph does not support the scoped answer.")
    excerpt = f"{exact['section']} {exact['title']}\n[p3] {paragraph['text']}\n".encode("utf-8")
    sources = [
        source("new-excerpt", "450.324-p3.txt", excerpt, ARCHIVE, "Original CFR section and paragraph extracted from the fixed 2025 volume."),
        source("followup-receipt", "scoped-follow-up.txt", followup, "local:govinfo-title23-scoped-follow-up", "Preserved result of the scoped lookup."),
    ]
    selections = [
        selection("resolved-citation", "new-excerpt", 2, 2, "§450.324 第 3 段明确达标地区至少每五年更新。"),
        selection("actual-followup-read", "followup-receipt", 15, 21, "保留已执行的范围取证和取到的原文节号。"),
    ]
    return paragraph["text"], sources, selections


def register(run, xml, root, phase):
    checked, excerpt, original, selected = inspect_wait(run)
    if phase != "wait":
        passage, follow_sources, follow_selections = inspect_followup(run, xml)
    manager = LocalWorkbench(root)
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "initial-source-inventory.csv",
            "dataset_label": "GovInfo excerpt initially admitted to GPT Researcher",
            "source_url": ARCHIVE, "license_note": "Paragraph counts from the captured annual CFR excerpt.",
            "sample_unit": "One excerpt file in the withheld-source run.", "group_columns": [],
            "key_columns": ["file"], "numeric_columns": ["paragraphs"], "target_column": None,
            "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": sha256(excerpt).hexdigest(),
                           "description": "Count labelled paragraphs in the one file supplied to the model."}}
    table = f"file,paragraphs\n450.326.txt,{len(excerpt.splitlines()) - 1}\n".encode()
    created = manager.create({"request_id": "citation-intake", "goal": QUERY, "max_tool_calls": 1,
                              "budget_ref": "local:gpt-researcher-cited-source-review",
                              "input": {"file_name": spec["file"], "csv_base64": encode(table),
                                        "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    plan = request(root, project, "citation-plan", plan={"question": QUERY,
                   "basis": "复核 GPT Researcher 的原报告和实际引用，再核对 2025 年度原文。",
                   "steps": "留存错答。发现研究对象不符时等待原问题的证据。有补充原文后只读取一次并核对段落。",
                   "expected_feedback": "保留相邻引文、等待原因与后续原文三项证据。"},
                   reason="缺失目标原文时，局部报告给出了相邻规定的四年期限。")
    manager.save_plan(plan)
    controller = ProjectController(project.root)
    if not project.status()["actions"]:
        controller.advance(request_id="citation-inventory", expected_state_version=project.status()["state_version"])
    recipe = json.loads(RECIPE.read_bytes())
    contributor = {"role": "operator_assistant", "label": "GPT Researcher citation review"}

    def attach(prefix, sources, selections, questions):
        upload = request(root, project, prefix + "-register", task_ref=project.evidence_task()["task_ref"],
                         contributor=contributor, sources=sources, selections=selections, remaining_questions=questions)
        manager.register_evidence(upload)
        read = request(root, project, prefix + "-read", recipe=recipe)
        result = manager.advance_recipe(read)
        if result["status"] != "completed":
            raise RuntimeError(f"The registered evidence was not read: {prefix}")
        return upload, read, result

    recorded = attach("citation-original", original, selected, [checked["requested_evidence"]])
    wait = request(root, project, "citation-wait-for-source", recipe=recipe)
    wait_result = manager.advance_recipe(wait)
    if wait_result["status"] != "waiting":
        raise RuntimeError("The original request should wait when only the adjacent regulation is present.")
    wait_file = root / "waiting-state.json"
    if not wait_file.exists():
        save(wait_file, project.status())
    waiting_state = json.loads(wait_file.read_bytes())
    if (len(waiting_state["evidence_actions"]) != 1
            or waiting_state["next_decision"]["remaining_questions"] != [QUERY]):
        raise RuntimeError("The original waiting state lacks the saved question or has too many reads.")
    if phase == "wait":
        return {"project_id": created["project_id"], "state": "waiting", "snapshot_ref": waiting_state["snapshot_ref"]}

    resumed = attach("citation-followup", follow_sources, follow_selections, [])
    state = project.status()
    actual = [observation for action in state["evidence_actions"] for observation in action["observations"]
              if observation.get("selection_id") == "resolved-citation"]
    if (len(state["actions"]) != 1 or len(state["evidence_actions"]) != 2 or len(actual) != 1
            or actual[0]["exact_text"] != f"[p3] {passage}\n" or state["next_decision"]["remaining_questions"] != []):
        raise RuntimeError("The resumed project does not contain the exact newly read source.")
    report = request(root, project, "citation-report")
    if manager.export(report)["status"] != "exported":
        raise RuntimeError("The resumed project report was not exported.")
    for method, body in ((manager.save_plan, plan), (manager.register_evidence, recorded[0]),
                         (manager.advance_recipe, recorded[1]), (manager.advance_recipe, wait),
                         (manager.register_evidence, resumed[0]), (manager.advance_recipe, resumed[1]),
                         (manager.export, report)):
        if not method(body)["replayed"]:
            raise RuntimeError(f"Original request did not replay: {body['request_id']}")
    if project.status() != state:
        raise RuntimeError("Replayed work changed the project ledger.")
    return {"project_id": created["project_id"], "waiting_snapshot": waiting_state["snapshot_ref"],
            "resumed_snapshot": state["snapshot_ref"], "status": "source_obtained",
            "remaining_case_questions": state["next_decision"]["remaining_questions"],
            "evidence_reads": 2, "replayed_requests": 7, "report": str(manager.binding()[1])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "xml", "root"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--phase", choices=("wait", "resume"), required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(register(args.run, args.xml, args.root, args.phase), indent=2, ensure_ascii=False))
