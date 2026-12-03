"""Recount both Fairlearn test splits in the ordinary Workbench and bind their evidence."""

import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

from run_fairlearn_credit_example import COMMIT, DATA_SHA
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from workbench_evidence_requests import encode, request, selection, source
from autoresearch.contracts import fingerprint
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


ARCHIVE = "https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients"
RECIPES = Path(__file__).resolve().parents[1] / "examples/research-recipes"
METHODS = ("unmitigated", "threshold_optimizer", "exponentiated_gradient")
FIELDS = ["source_row", "label", "group", *METHODS]
QUESTION = "独立验证集选择的 Fairlearn 干预，在两种固定测试切分中缩小了多少分组误差，代价是什么？"
REMAINING = "两次切分来自同一公开数据集；需要独立数据集验证效果大小和适用条件。"


def load_split(root, name):
    files = {key: (root / filename).read_bytes() for key, filename in
             (("design", "design.json"), ("validation", "validation.json"), ("metrics", "metrics.json"),
              ("audit", "audit.json"), ("predictions", "test-predictions.csv"))}
    design, validation, metrics, audit = (json.loads(files[key]) for key in ("design", "validation", "metrics", "audit"))
    digest = sha256(files["predictions"]).hexdigest()
    csv_input = csv.DictReader(io.StringIO(files["predictions"].decode("utf-8"), newline=""))
    rows = list(csv_input)
    split_ids = [set(design[key]) for key in ("training_ids", "validation_ids", "test_ids")]
    if (metrics["commit"] != COMMIT or metrics["data_sha256"] != DATA_SHA or design["source_sha256"] != DATA_SHA
            or digest != metrics["predictions_sha256"] or digest != audit["predictions_sha256"]
            or metrics["selected_arm"] != validation["selected_arm"] or audit["all_metrics_agree"] is not True
            or csv_input.fieldnames != FIELDS or len(rows) != metrics["test_rows"] or len(rows) != 10500
            or [int(row["source_row"]) for row in rows] != design["test_ids"]
            or [len(group) for group in split_ids] != [15600, 3900, 10500] or len(set.union(*split_ids)) != 30000
            or any(row["group"] not in ("female", "male")
                   or any(row[key] not in ("0", "1") for key in ("label", *METHODS)) for row in rows)):
        raise ValueError(f"Saved protocol or predictions differ for {name}.")
    return {"name": name, "files": files, "rows": rows, "metrics": metrics,
            "validation": validation, "audit": audit, "ids": split_ids[-1]}


def verify_group_counts(profile, splits):
    groups = {item["group_id"]: item for item in profile["groups"]}
    expected_groups = 2 * sum(len(split["metrics"]["group_counts"]) for split in splits)
    expected_rows = sum(split["metrics"]["test_rows"] for split in splits)
    if (profile["numeric_columns"] != list(METHODS) or profile["group_columns"] != ["split", "group", "label"]
            or profile["summary"]["group_count"] != expected_groups or profile["summary"]["complete_group_rows"] != expected_rows
            or profile["summary"]["incomplete_group_rows"] != 0):
        raise RuntimeError("The native grouped audit did not cover every group and test record.")
    zero_index = profile["counts_order"].index("zero")
    finite_index = profile["counts_order"].index("finite")
    checked = 0
    for split in splits:
        for index, method in enumerate(METHODS):
            expected = split["audit"]["confusion_counts"][method]["by_group"]
            for group, confusion in expected.items():
                for label, negative, positive in (("0", "tn", "fp"), ("1", "fn", "tp")):
                    group_id = "group-" + fingerprint([split["name"], group, label])
                    native = groups[group_id]
                    counts = native["numeric_counts"][index]
                    observed = {negative: counts[zero_index], positive: native["rows"] - counts[zero_index]}
                    if counts[finite_index] != native["rows"] or observed != {k: confusion[k] for k in observed}:
                        raise RuntimeError(f"Native confusion counts differ for {split['name']}/{group}/{method}.")
                    checked += 2
    return checked


def evidence(splits):
    summaries, sources, selections = [], [], []
    for i, split in enumerate(splits, 1):
        name, metrics, files = split["name"], split["metrics"], split["files"]
        chosen = metrics["selected_arm"]
        base, selected = metrics["metrics"]["unmitigated"], metrics["metrics"][chosen]
        summaries.extend([
            f"{name} | {chosen} | 组间差距 {base['equalized_odds_difference']:.6f} → {selected['equalized_odds_difference']:.6f}",
            f"{name} | 平衡准确率 {base['overall']['balanced_accuracy']:.6f} → {selected['overall']['balanced_accuracy']:.6f}",
        ])
        for key, suffix, note in (
                ("predictions", "csv", "Unmodified saved rows from the pinned UCI demonstration."),
                ("validation", "txt", "The decision was frozen before test evaluation."),
                ("metrics", "txt", "Saved Fairlearn evaluation of the three arms.")):
            identifier = f"{name}-{key}"
            sources.append(source(identifier, f"{identifier}.{suffix}", files[key],
                                  f"local:fairlearn-credit/{name}/{key}", note))
            end = 3 if key == "predictions" else min(14, len(files[key].splitlines()))
            selections.append(selection(f"read-{identifier}", identifier, 1, end,
                                        f"{name} 的原预测、验证选择或测试指标。"))
        for offset, detail in enumerate(("组间差距", "平衡准确率"), 0):
            line = 2 * i - 1 + offset
            selections.append(selection(f"compare-{name}-{offset}", "comparison", line, line, f"{name} 的{detail}。"))
    summaries.append(f"按分组和实际标签复点 8 组、24 个模型组、48 个混淆矩阵单元。{REMAINING}")
    sources.append(source("comparison", "split-comparison.txt", ("\n".join(summaries) + "\n").encode("utf-8"),
                          "local:fairlearn-credit/native-counts", "Comparison after independently verified group counts."))
    selections.append(selection("remaining-split-question", "comparison", len(summaries), len(summaries), REMAINING))
    return sources, selections


def register(first, second, root):
    splits = [load_split(first, "split-a"), load_split(second, "split-b")]
    overlap = len(splits[0]["ids"] & splits[1]["ids"])
    if overlap == 10500:
        raise ValueError("Provide two distinct test-row sets.")
    csv_output = io.StringIO()
    writer = csv.DictWriter(csv_output, ["split", *FIELDS], lineterminator="\n")
    writer.writeheader()
    for split in splits:
        writer.writerows({"split": split["name"], **row} for row in split["rows"])
    table = csv_output.getvalue().encode("utf-8")
    filename = "two-split-predictions.csv"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": filename,
            "dataset_label": "Fairlearn credit example, two held-out prediction sets",
            "source_url": ARCHIVE, "license_note": "UCI I-Cheng Yeh, CC BY 4.0. Local predictions from pinned Fairlearn methods.",
            "sample_unit": "One test row within one split. Splits may share individuals.",
            "group_columns": ["split", "group", "label"], "key_columns": ["split", "source_row"],
            "numeric_columns": list(METHODS), "target_column": None, "target_unit": None,
            "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": DATA_SHA, "description": "Two saved prediction tables joined by adding the split identifier."}}
    manager = LocalWorkbench(root)
    manager.create({"request_id": "fairlearn-intake", "goal": QUESTION, "max_tool_calls": 2,
                    "budget_ref": "local:fairlearn-credit-holdout", "input": {"file_name": filename,
                    "csv_base64": encode(table), "spec_base64": encode(json.dumps(spec).encode("utf-8"))}})
    project, _ = manager.binding()
    plan = request(root, project, "fairlearn-plan", plan={"question": QUESTION,
                   "basis": "原始预测、独立验证候选和 UCI 固定数据版本。两个测试集合可以有交集。",
                   "steps": "检查主键和二元预测。按切分、分组和真实标签重算，再读已经选定的方案和测试指标。",
                   "expected_feedback": "分别报告平衡准确率与两类错判差距，保留跨数据集待验的问题。"},
                   reason="检查一次切分上的改善在另一切分中是否仍出现。")
    manager.save_plan(plan)
    controller = ProjectController(project.root)
    primary = request(root, project, "fairlearn-primary")
    primary_args = {key: primary[key] for key in ("request_id", "expected_state_version")}
    if controller.advance(**primary_args)["status"] != "completed":
        raise RuntimeError("The original binary prediction table was not audited.")
    grouped = request(root, project, "fairlearn-native-group", recipe=json.loads((RECIPES / "tabular-group-first.json").read_bytes()))
    if manager.advance_recipe(grouped)["status"] != "completed":
        raise RuntimeError("The workbench did not run its grouped audit.")
    state = project.status()
    actions = [x for x in state["actions"] if x["command"] == "data.grouped-quality-profile" and x["status"] == "completed"]
    if len(actions) != 1:
        raise RuntimeError("Expected exactly one native grouped action.")
    profile = json.loads((project.root / actions[0]["artifact"]).read_bytes())["tool_result"]["result"]
    checked = verify_group_counts(profile, splits)
    sources, selections = evidence(splits)
    upload = request(root, project, "fairlearn-evidence", task_ref=project.evidence_task()["task_ref"],
                     contributor={"role": "operator_assistant", "label": "Fairlearn held-out split evaluation"},
                     sources=sources, selections=selections, remaining_questions=[REMAINING])
    manager.register_evidence(upload)
    review = request(root, project, "fairlearn-source-review", recipe=json.loads((RECIPES / "tabular-source-first.json").read_bytes()))
    if manager.advance_recipe(review)["status"] != "completed":
        raise RuntimeError("The declared test evidence was not read.")
    final = project.status()
    report = request(root, project, "fairlearn-report")
    if (manager.export(report)["status"] != "exported" or len(final["actions"]) != 2
            or len(final["evidence_actions"]) != 1 or final["next_decision"]["remaining_questions"] != [REMAINING]):
        raise RuntimeError("The exported project differs from the verified evidence state.")
    calls = ((manager.save_plan, plan), (manager.advance_recipe, grouped), (manager.register_evidence, upload),
             (manager.advance_recipe, review), (manager.export, report))
    if (not controller.advance(**primary_args)["replayed"] or any(not call(body)["replayed"] for call, body in calls)
            or final != project.status()):
        raise RuntimeError("Original requests should replay without changing research state.")
    return {"project_id": final["id"], "snapshot_ref": final["snapshot_ref"], "test_row_overlap": overlap,
            "verified_confusion_cells": checked, "replayed_requests": 6, "report": str(manager.binding()[1])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("first", "second", "root"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(register(args.first, args.second, args.root), ensure_ascii=False, indent=2))
