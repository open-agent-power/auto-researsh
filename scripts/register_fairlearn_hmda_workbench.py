"""Retain the independent HMDA fit and verify its source boundary in the Workbench."""

import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

from register_fairlearn_workbench import ARCHIVE, FIELDS, METHODS, RECIPES, verify_group_counts
from run_fairlearn_hmda_transfer import COMMIT, CREDIT_SHA, SOURCE_SHA, SOURCE_URL
from workbench_evidence_requests import encode, request, selection, source
from autoresearch.contracts import ResearchError
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


PRIOR_REPORT = (Path(__file__).resolve().parents[1] / "docs/project/workbuddy/w04-fairlearn-credit-loan-20261122.md")
PRIOR_REPORT_SHA = "de0cfe6230c3f8c3c20ef391ec787e89687152d25cbac9e29b4161b414a6ec19"
SPLIT = "hmda-de-2019"
QUESTION = "Fairlearn 的分组差距与准确率取舍，在独立的 Delaware 房贷申请拒绝数据上如何变化？"
REMAINING = "2019 年 Delaware 的结果仅适用于本次 HMDA 切分；跨地区、年份及人群仍需新的独立证据。"


def load_run(run):
    originals = {key: (run / f"{key}.json").read_bytes() for key in ("design", "validation", "metrics", "audit", "transfer")}
    design, validation, metrics, audit, transfer = (json.loads(raw) for raw in originals.values())
    predictions = (run / "test-predictions.csv").read_bytes()
    digest = sha256(predictions).hexdigest()
    reader = csv.DictReader(io.StringIO(predictions.decode("utf-8"), newline=""))
    rows = list(reader)
    if (design["source_sha256"] != SOURCE_SHA or design["source_url"] != SOURCE_URL
            or metrics["data_sha256"] != SOURCE_SHA or metrics["commit"] != COMMIT
            or transfer["prior_data_sha256"] != CREDIT_SHA or transfer["data_sha256"] != SOURCE_SHA
            or digest != metrics["predictions_sha256"] or digest != audit["predictions_sha256"]
            or audit["all_metrics_agree"] is not True or metrics["selected_arm"] != validation["selected_arm"]
            or metrics["selected_arm"] != transfer["selected_arm"] or reader.fieldnames != FIELDS
            or len(rows) != 13481 or len(rows) != metrics["test_rows"] or len(rows) != audit["test_rows"]
            or [int(row["source_row"]) for row in rows] != design["test_ids"]
            or any(row["group"] not in ("female", "male") or any(row[key] not in ("0", "1")
                                                                for key in ("label", *METHODS)) for row in rows)):
        raise ValueError("The independent HMDA protocol, source or saved predictions do not match.")
    return rows, originals, metrics, audit


def check_source_scope(project, action_id, prior, metrics):
    prior_id, hmda_id = f"{action_id}:read-uci-result", f"{action_id}:read-hmda-identity"
    prior_digest, hmda_digest = sha256(prior).hexdigest(), sha256(metrics).hexdigest()
    prior_hit = project.knowledge(need="ExponentiatedGradient 0.702545", limit=1,
                                  document_id=prior_id, source_sha256=prior_digest)
    hmda_hit = project.knowledge(need="data_sha256", limit=1, document_id=hmda_id, source_sha256=hmda_digest)
    if (not prior_hit["evidence"] or "0.702545" not in prior_hit["evidence"][0]["quote"]
            or not hmda_hit["evidence"] or SOURCE_SHA not in hmda_hit["evidence"][0]["quote"]):
        raise RuntimeError("The scoped queries did not recover their independently identified information.")
    try:
        project.knowledge(need="data_sha256", limit=1, document_id=prior_id, source_sha256=hmda_digest)
    except ResearchError as error:
        if error.code != "INVALID_SOURCE_SELECTION":
            raise
    else:
        raise RuntimeError("The HMDA source identity must not resolve the old credit report.")
    return {"prior_credit": prior_hit, "hmda": hmda_hit, "wrong_pair": "INVALID_SOURCE_SELECTION"}


def register(run, root):
    rows, originals, metrics, audit = load_run(run)
    prior = PRIOR_REPORT.read_bytes()
    if sha256(prior).hexdigest() != PRIOR_REPORT_SHA:
        raise ValueError("The cited prior-credit report does not match its frozen content.")
    csv_output = io.StringIO()
    writer = csv.DictWriter(csv_output, ["split", *FIELDS], lineterminator="\n")
    writer.writeheader()
    writer.writerows({"split": SPLIT, **row} for row in rows)
    filename = "hmda-test-predictions.csv"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": filename,
            "dataset_label": "2019 Delaware HMDA held-out denial predictions", "source_url": SOURCE_URL,
            "license_note": "CFPB/FFIEC public HMDA Data Browser disclosure. Run predictions are local derivatives.",
            "sample_unit": "One public HMDA application record in the frozen test split.",
            "group_columns": ["split", "group", "label"], "key_columns": ["split", "source_row"],
            "numeric_columns": list(METHODS), "target_column": None, "target_unit": None,
            "delimiter": ",", "missing_tokens": [""], "provenance": {"origin_sha256": SOURCE_SHA,
            "description": "Preserved test predictions with a single added split identifier."}}
    manager = LocalWorkbench(root)
    intake = manager.create({"request_id": "hmda-intake", "goal": QUESTION, "max_tool_calls": 2,
                             "budget_ref": "local:fairlearn-hmda-holdout-20261123", "input": {"file_name": filename,
                             "csv_base64": encode(csv_output.getvalue().encode()), "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    if project.status()["id"] != intake["project_id"]:
        raise ValueError("The original HMDA project is not active in this workbench.")
    plan = request(root, project, "hmda-plan", plan={"question": QUESTION,
                   "basis": "固定 HMDA 数据、验证决定、逐行预测及旧 UCI 实验原报告。",
                   "steps": "按数据组与标签复核三臂混淆矩阵，再读取不同数据的证据身份和结论边界。",
                   "expected_feedback": "分别保留新旧准确率、FPR/FNR 的差距及预测目标。"},
                   reason="旧报告的第二次切分不能为独立数据提供数值。")
    plan_reply = manager.save_plan(plan)
    controller = ProjectController(project.root)
    primary = request(root, project, "hmda-primary")
    primary_reply = controller.advance(request_id=primary["request_id"], expected_state_version=primary["expected_state_version"])
    grouped = request(root, project, "hmda-native-group", recipe=json.loads((RECIPES / "tabular-group-first.json").read_bytes()))
    group_reply = manager.advance_recipe(grouped)
    state = project.status()
    groups = [x for x in state["actions"] if x["command"] == "data.grouped-quality-profile" and x["status"] == "completed"]
    if primary_reply["status"] != "completed" or group_reply["status"] != "completed" or len(groups) != 1:
        raise RuntimeError("The original HMDA predictions must complete both native audit actions.")
    profile = json.loads((project.root / groups[0]["artifact"]).read_bytes())["tool_result"]["result"]
    checked = verify_group_counts(profile, [{"name": SPLIT, "metrics": metrics, "audit": audit}])

    sources = [source("prior-credit", "uci-credit-report.txt", prior, ARCHIVE, "Prior UCI study report, not HMDA evidence.")]
    selections = [selection("read-uci-result", "prior-credit", 44, 44, "旧 UCI 同数据第二次切分的平衡准确率和差距。")]
    for key, start, end, detail in (
            ("metrics", 2, 4, "HMDA 原指标中的固定数据身份。"),
            ("validation", 2, 20, "在测试评分前就已保存的验证集三臂结果。"),
            ("transfer", 2, 9, "验证选中臂在 HMDA 测试上的组间误差与准确率变化。")):
        name = "hmda-identity" if key == "metrics" else "hmda-" + key
        sources.append(source(name, name + ".txt", originals[key], SOURCE_URL, "Unmodified artifact of the HMDA fit."))
        selections.append(selection("read-" + name, name, start, end, detail))
    upload = request(root, project, "hmda-evidence", task_ref=project.evidence_task()["task_ref"],
                     contributor={"role": "operator_assistant", "label": "Fairlearn HMDA held-out comparison"},
                     sources=sources, selections=selections, remaining_questions=[REMAINING])
    upload_reply = manager.register_evidence(upload)
    review = request(root, project, "hmda-source-review", recipe=json.loads((RECIPES / "tabular-source-first.json").read_bytes()))
    review_reply = manager.advance_recipe(review)
    final = project.status()
    if (review_reply["status"] != "completed" or len(final["actions"]) != 2 or len(final["evidence_actions"]) != 1
            or final["next_decision"]["remaining_questions"] != [REMAINING]):
        raise RuntimeError("The workbench did not preserve the paired source read and its scope limits.")
    scoped = check_source_scope(project, final["evidence_actions"][0]["id"], prior, originals["metrics"])
    report = request(root, project, "hmda-report")
    exported = manager.export(report)
    if exported["status"] != "exported" or final != project.status():
        raise RuntimeError("The report or scoped queries changed the saved research state.")
    receipts = (intake, plan_reply, primary_reply, group_reply, upload_reply, review_reply, exported)
    return {"project_id": final["id"], "snapshot_ref": final["snapshot_ref"], "verified_confusion_cells": checked,
            "replayed_requests": sum(reply["replayed"] for reply in receipts), "scoped": scoped,
            "budget": final["budget"], "report": str(manager.binding()[1])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(register(args.run, args.root), ensure_ascii=False, indent=2))
