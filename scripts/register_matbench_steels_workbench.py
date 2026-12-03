"""Bind published and train-support results to the native workbench audit."""

import argparse
import csv
from hashlib import sha256
import io
import json
from math import isclose
from pathlib import Path
from statistics import mean
import sys

from run_matbench_steels_official import COMMIT, HASHES
from workbench_evidence_requests import encode, request, selection, source

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.contracts import fingerprint
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.project_controller import ProjectController


ARCHIVE = "https://matbench.materialsproject.org/Leaderboards%20Per-Task/matbench_v0.1_matbench_steels"
RECIPES = Path(__file__).resolve().parents[1] / "examples/research-recipes"
QUESTION = "只用训练折成分距离判断材料覆盖，能否定位原发布预测的高误差样本？"
NEXT = "距离标记仍会漏掉大误差。下一步核对漏标样本是否可取得加工、热处理或微结构记录。"
NUMERIC = ["nearest_train_distance", "amm_absolute_error_mpa", "knn_absolute_error_mpa", "amm_tail", "knn_tail"]


def read_rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"), newline="")))


def register(score, support, root):
    originals = {key: path.read_bytes() for key, path in
                 (("published-score", score / "published-score-audit.json"),
                  ("published-predictions", score / "published-predictions-by-fold.csv"),
                  ("support-design", support / "design.json"), ("support-score", support / "support-result.json"),
                  ("support-rows", support / "support-by-row.csv"))}
    audit, design, feedback = (json.loads(originals[key]) for key in ("published-score", "support-design", "support-score"))
    published, adapted = (read_rows(originals[key]) for key in ("published-predictions", "support-rows"))
    if (audit["upstream_commit"] != COMMIT or audit["hashes"] != HASHES or audit["verified_scores"] != 20
            or design["data_sha256"] != HASHES["data"] or design["splits_sha256"] != HASHES["folds"]
            or len(published) != len(adapted) or len(adapted) != 312
            or len({row["row_id"] for row in adapted}) != 312):
        raise ValueError("The scoring and support runs are not the pinned benchmark.")
    for initial, row in zip(published, adapted):
        flagged = float(row["nearest_train_distance"]) > feedback["folds"][row["fold"]]["threshold"]
        if ((initial["fold"], initial["row_id"]) != (row["fold"], row["row_id"])
                or float(initial["yield_strength_mpa"]) != float(row["yield_mpa"])
                or float(initial["published_prediction_mpa"]) != float(row["amm_prediction_mpa"])
                or float(initial["absolute_error_mpa"]) != float(row["amm_absolute_error_mpa"])
                or row["above_train_threshold"] != str(flagged)):
            raise ValueError(f"Original prediction, support threshold, or row identity differs: {row['row_id']}")

    tail_ids = {}
    for arm in ("amm", "knn"):
        metric = arm + "_absolute_error_mpa"
        count = round(len(adapted) * design["evaluation_tail"])
        tail_ids[arm] = {row["row_id"] for row in sorted(adapted, key=lambda row: (-float(row[metric]), row["row_id"]))[:count]}
        flagged = [row for row in adapted if row["above_train_threshold"] == "True"]
        unflagged = [row for row in adapted if row["above_train_threshold"] == "False"]
        result = feedback[arm]
        if (count != result["top_error_count"] or len(flagged) != result["flagged_count"]
                or len(unflagged) != result["unflagged_count"]
                or sum(row["row_id"] in tail_ids[arm] for row in flagged) != result["flagged_top_errors"]
                or not isclose(mean(float(row[metric]) for row in flagged), result["flagged_mae_mpa"])
                or not isclose(mean(float(row[metric]) for row in unflagged), result["unflagged_mae_mpa"])):
            raise ValueError(f"Saved support metrics do not match the evidence rows: {arm}")

    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["fold", "row_id", "support_band", *NUMERIC])
    for row in adapted:
        writer.writerow([row["fold"], row["row_id"], "distance-flag" if row["above_train_threshold"] == "True" else "other",
                         *[row[key] for key in NUMERIC[:3]], *[int(row["row_id"] in tail_ids[arm]) for arm in ("amm", "knn")]])
    filename = "steel-support-rows.csv"
    spec = {"schema_version": "tabular-quality-spec-v1", "file": filename,
            "dataset_label": "Matbench steels official folds and training composition support",
            "source_url": ARCHIVE, "license_note": "Matbench / Citrine, CC BY 4.0, with local error-review flags.",
            "sample_unit": "One official held-out material row.", "group_columns": ["support_band"], "key_columns": ["row_id"],
            "numeric_columns": NUMERIC, "target_column": None, "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": HASHES["data"], "description": "Official predictions plus training-distance and top-error flags."}}
    manager = LocalWorkbench(root)
    manager.create({"request_id": "matbench-intake", "goal": QUESTION, "max_tool_calls": 2,
                    "budget_ref": "local:matbench-steels-support", "input": {"file_name": filename,
                    "csv_base64": encode(output.getvalue().encode("utf-8")), "spec_base64": encode(json.dumps(spec).encode())}})
    project, _ = manager.binding()
    plan = request(root, project, "matbench-plan", plan={"question": QUESTION,
                   "basis": "AMMExpress 官方折、实际逐条预测、训练集最近邻距离及本机 5 近邻结果。",
                   "steps": "检查五折逐条表格。按是否超过训练距离阈值分组，核对高误差漏标。",
                   "expected_feedback": NEXT}, reason="评分已经复算。进一步检验训练集覆盖能否给出有效的补证线索。")
    manager.save_plan(plan)
    controller = ProjectController(project.root)
    primary = request(root, project, "matbench-primary")
    primary_args = {key: primary[key] for key in ("request_id", "expected_state_version")}
    if controller.advance(**primary_args)["status"] != "completed":
        raise RuntimeError("The workbench did not audit the official test rows.")
    group = request(root, project, "matbench-group", recipe=json.loads((RECIPES / "tabular-group-first.json").read_bytes()))
    if manager.advance_recipe(group)["status"] != "completed":
        raise RuntimeError("The native grouped profile did not run.")
    action, = [a for a in project.status()["actions"] if a["command"] == "data.grouped-quality-profile"]
    profile = json.loads((project.root / action["artifact"]).read_bytes())["tool_result"]["result"]
    by_band = {entry["group_id"]: entry for entry in profile["groups"]}
    zero = profile["counts_order"].index("zero")
    for band, flag in (("distance-flag", True), ("other", False)):
        entry = by_band["group-" + fingerprint([band])]
        for arm in ("amm", "knn"):
            actual = entry["rows"] - entry["numeric_counts"][NUMERIC.index(arm + "_tail")][zero]
            expected = feedback[arm]["flagged_top_errors"] if flag else feedback[arm]["top_error_count"] - feedback[arm]["flagged_top_errors"]
            if actual != expected:
                raise RuntimeError("Grouped workbench counts differ from the support test.")

    base = audit["aggregates"]["mae"]["mean"]
    amm = feedback["amm"]
    summary = [f"官方 AMMExpress 五折 MAE {base:.2f} MPa。本机 5 近邻 MAE {feedback['mean_fold_knn_mae_mpa']:.2f} MPa。",
               f"标记 {amm['flagged_count']} 条。AMMExpress 标记组与其余组 MAE 分别 {amm['flagged_mae_mpa']:.2f} 和 {amm['unflagged_mae_mpa']:.2f} MPa。",
               f"标记覆盖 {amm['flagged_top_errors']} / {amm['top_error_count']} 个 AMMExpress 高误差，仍有 {amm['top_error_count']-amm['flagged_top_errors']} 个未标记。",
               NEXT]
    originals["conclusions"] = ("\n".join(summary) + "\n").encode()
    sources = [source(key, key + ".txt", raw, f"local:matbench-steels/{key}",
                      "Pinned original-fold evidence or the local composition-support evaluation.")
               for key, raw in originals.items()]
    selections = [selection("steel-" + str(i), "conclusions", i, i, line) for i, line in enumerate(summary, 1)]
    upload = request(root, project, "matbench-evidence", task_ref=project.evidence_task()["task_ref"],
                     contributor={"role": "operator_assistant", "label": "Matbench official-fold support check"},
                     sources=sources, selections=selections, remaining_questions=[NEXT])
    manager.register_evidence(upload)
    review = request(root, project, "matbench-read", recipe=json.loads((RECIPES / "tabular-source-first.json").read_bytes()))
    if manager.advance_recipe(review)["status"] != "completed":
        raise RuntimeError("The registered support feedback was not read.")
    state = project.status()
    report = request(root, project, "matbench-report")
    if (manager.export(report)["status"] != "exported" or len(state["actions"]) != 2
            or len(state["evidence_actions"]) != 1 or state["next_decision"]["remaining_questions"] != [NEXT]):
        raise RuntimeError("The report did not preserve the native support feedback.")
    replay = ((manager.save_plan, plan), (manager.advance_recipe, group), (manager.register_evidence, upload),
              (manager.advance_recipe, review), (manager.export, report))
    if not controller.advance(**primary_args)["replayed"] or any(not call(body)["replayed"] for call, body in replay) or state != project.status():
        raise RuntimeError("Replaying the original requests changed the project.")
    return {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "tested_rows": len(adapted),
            "replayed_requests": 6, "report": str(manager.binding()[1])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("score", "support", "root"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(register(args.score, args.support, args.root), ensure_ascii=False, indent=2))
