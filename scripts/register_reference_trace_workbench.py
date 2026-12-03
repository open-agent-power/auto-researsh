"""Register the data-to-paper and Agent Laboratory evidence in one Workbench project."""

import argparse
import csv
import io
import json
from hashlib import sha256
from pathlib import Path
import sys

from workbench_evidence_requests import encode, request, selection, source

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


UPSTREAM = "https://github.com/Technion-Kishony-lab/data-to-paper/tree/81df14c4b9600466e645c3b2b336cc54daa3df3a/src/data_to_paper/projects/social_network"
RECIPE = Path(__file__).resolve().parents[1] / "examples/research-recipes/tabular-source-first.json"
QUESTION = "同一个数据数字出现在不同计数项时，如何确认正确引用并在出处缺失时等待？"
NEXT = "缺出处的控制情境等待 distinct directed pairs 的授权来源 graph2a，不能重数或接受相邻计数。"


def attachment(identifier, path, description):
    return source(identifier, path.with_suffix(".txt").name, path.read_bytes(),
                  f"local:research-reference-trace/{identifier}", description)


def register(trace_dir, plan_dir, root):
    trace_path = trace_dir / "trace-summary.json"
    plan_path = plan_dir / "summary.json"
    trace, plans = (json.loads(path.read_bytes()) for path in (trace_path, plan_path))
    design_path = plan_dir / "design.json"
    design = json.loads(design_path.read_bytes())
    if (trace["counts"]["member records"] != 475 or trace["counts"]["distinct directed pairs"] != 13289
            or trace["conversation_messages"] != 11 or trace["native_replay"]["messages"] != 22
            or design["source_sha256"] != sha256(trace_path.read_bytes()).hexdigest()
            or plans["target-present"]["outcome"]["status"] != "citation_mismatch"
            or plans["target-withheld"]["outcome"]["status"] != "waiting"
            or plans["target-withheld"]["outcome"]["local_checks"] != 0):
        raise ValueError("Expected the original trace and the two source-bound continuation results.")
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(["case", "upstream_accepted", "typed_count_accepted"])
    for key, decisions in trace["checks"].items():
        writer.writerow([key, int(decisions["upstream"] == "accepted"), int(decisions["exact_count"] == "accepted")])
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "source-case-observations.csv",
            "dataset_label": "Observed original and typed count validator decisions",
            "source_url": UPSTREAM, "license_note": "Captured local decisions using the fixed public demonstration.",
            "sample_unit": "One actually executed citation input.", "group_columns": [], "key_columns": ["case"],
            "numeric_columns": ["upstream_accepted", "typed_count_accepted"], "target_column": None,
            "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": design["source_sha256"], "description": "Five actual outcomes of the source validator."}}
    manager = LocalWorkbench(root)
    manager.create({"request_id": "reference-intake", "goal": QUESTION, "max_tool_calls": 1,
                    "budget_ref": "local:reference-trace", "input": {"file_name": spec["file"],
                    "csv_base64": encode(text.getvalue().encode()), "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    plan = request(root, project, "reference-plan", plan={"question": QUESTION,
                   "basis": "原始数据计数、发布程序的引用测试，本机重放及原规划阶段证据。",
                   "steps": "先核对原引用和逐案结果，再读取模型建议、拒绝原因以及有出处和缺出处的决定。",
                   "expected_feedback": NEXT}, reason="相同数值可能来自不同计数项，先查量名和出处。")
    manager.save_plan(plan)
    controller = ProjectController(project.root)
    primary = request(root, project, "reference-primary")
    primary_args = {key: primary[key] for key in ("request_id", "expected_state_version")}
    if controller.advance(**primary_args)["status"] != "completed":
        raise RuntimeError("The five real outcomes were not audited.")
    recipe = json.loads(RECIPE.read_bytes())
    replay = [(manager.save_plan, plan)]

    def ingest(prefix, originals, highlights, remaining):
        upload = request(root, project, prefix + "-register", task_ref=project.evidence_task()["task_ref"],
                         contributor={"role": "operator_assistant", "label": "Reference workflow replay"},
                         sources=originals, selections=highlights, remaining_questions=remaining)
        manager.register_evidence(upload)
        read = request(root, project, prefix + "-read", recipe=recipe)
        if manager.advance_recipe(read)["status"] != "completed":
            raise RuntimeError(f"No actual evidence read completed for {prefix}.")
        replay.extend(((manager.register_evidence, upload), (manager.advance_recipe, read)))

    ingest("reference-trace", [attachment("trace", trace_path, "Original local case results."),
           attachment("anchors", trace_dir / "source-targets.tex", "Generated with the pinned upstream reference API."),
           attachment("links", trace_dir / "report-links.tex", "Draft links resolving to the registered targets.")],
           [selection("source-counts", "anchors", 1, 4, "四项计数分别绑定量名和出处。"),
            selection("linked-claim", "links", 3, 3, "不同有向对使用自己的出处，即使边记录数相等。")],
           ["在已核数字相同的情况下，用有出处与缺出处两种条件核下一步计划。"])
    decision_lines = []
    for name, result in plans.items():
        decision_lines.append(f"{name} | 模型：{result['plan']} | 接续：{result['continuation']['selected_action']} | 读取后核对 {result['outcome']['local_checks']} 次")
    decisions = ("\n".join(decision_lines + [NEXT]) + "\n").encode("utf-8")
    ingest("reference-continuation", [attachment("planner", plan_path, "Both original model choices and the evidence continuation."),
           attachment("planner-design", design_path, "Pinned plan phase and restricted source identities."),
           source("decisions", "observed-decisions.txt", decisions, "local:research-reference-trace/actions", "Observed adoption and wait state.")],
           [selection("both-decisions", "decisions", 1, 2, "原重数建议未采用，有出处时核引用，缺出处时等待。"),
            selection("withheld-gap", "decisions", 3, 3, NEXT)], [NEXT])
    state = project.status()
    if (len(state["actions"]) != 1 or len(state["evidence_actions"]) != 2
            or state["next_decision"]["remaining_questions"] != [NEXT]):
        raise RuntimeError("The project did not preserve the actual source wait.")
    report = request(root, project, "reference-report")
    if manager.export(report)["status"] != "exported":
        raise RuntimeError("The source reviews could not be exported.")
    replay.append((manager.export, report))
    if not controller.advance(**primary_args)["replayed"] or any(not call(body)["replayed"] for call, body in replay) or state != project.status():
        raise RuntimeError("The original case requests did not replay in place.")
    return {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "evidence_reads": len(state["evidence_actions"]),
            "replayed_requests": len(replay) + 1, "report": str(manager.binding()[1])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trace", "plan", "root"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(register(args.trace, args.plan, args.root), ensure_ascii=False, indent=2))
