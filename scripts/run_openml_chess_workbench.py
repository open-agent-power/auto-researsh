"""Run the two-action workbench audit on public or locally retrained OpenML predictions."""

import argparse
from base64 import b64encode
from collections import Counter
import csv
from io import StringIO
import json
from pathlib import Path
import sys

from scipy.io import arff

from recompute_openml_chess import compare
from retrain_openml_chess import RUN_IDS, audit
from workbench_evidence_requests import request, selection, source

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.contracts import fingerprint
from autoresearch.local_workbench import LocalWorkbench


def attach_retraining(workbench, workspace, project, retrained, scores, disagreements):
    files = ["retrain-audit.json", *[f"run-{run_id}-predictions.csv" for run_id in RUN_IDS],
             *[f"run-{run_id}-weka.log" for run_id in RUN_IDS]]
    assets = [source(f"weka-{i}", name if not name.endswith(".log") else Path(name).with_suffix(".txt").name,
                     (retrained / name).read_bytes(), f"local:openml-chess/{name}", "Actual offline Weka training output.")
              for i, name in enumerate(files)]
    notes = [f"OpenML run {score['run_id']}: refitted all ten official folds. "
             f"Correct {score['correct']}/{score['rows']}, label differences {len(score['label_differences'])}, "
             f"max probability difference {score['max_probability_delta']:.9g}." for score in scores]
    next_check = f"Investigate the {disagreements} differing decisions between the two refitted models using the original held-out rows."
    assets.append(source("weka-summary", "weka-retraining-summary.txt", ("\n".join(notes) + "\n").encode(),
                         "local:openml-chess/retraining-summary", "Summary derived from both actual Weka runs."))
    upload = request(workspace, project, "openml-retraining-evidence", task_ref=project.evidence_task()["task_ref"],
                     contributor={"role": "operator_assistant", "label": "OpenML Weka reproduction"}, sources=assets,
                     selections=[selection("weka-scores", "weka-summary", 1, 2, "Both local refits and their comparisons with the original runs.")],
                     remaining_questions=[next_check])
    workbench.register_evidence(upload)
    recipe_path = Path(__file__).resolve().parents[1] / "examples/research-recipes/tabular-source-first.json"
    review = request(workspace, project, "openml-retraining-read", recipe=json.loads(recipe_path.read_bytes()))
    if workbench.advance_recipe(review)["status"] != "completed":
        raise RuntimeError("The workbench did not read the registered Weka results.")
    snapshot = project.status()
    export = request(workspace, project, "openml-retraining-report")
    if len(snapshot["evidence_actions"]) != 1 or workbench.export(export)["status"] != "exported":
        raise RuntimeError("The workbench report or source read was not recorded.")
    for fn, args in ((workbench.register_evidence, upload), (workbench.advance_recipe, review), (workbench.export, export)):
        if not fn(args)["replayed"]:
            raise RuntimeError("The Weka source request did not replay in place.")
    if snapshot != project.status():
        raise RuntimeError("The Weka source replays changed the accepted state.")
    return {"report": str(workbench.binding()[1]), "snapshot_ref": snapshot["snapshot_ref"], "evidence_read": 1,
            "evidence_requests_replayed": 3}


def run(bundle, workspace, retrained=None):
    if retrained is None:
        scores = [compare(bundle, run_id) for run_id in RUN_IDS]
        label = "OpenML-CC18 task 3, public runs 28 and 78"
        provenance = "Independently matched both public prediction files to the original labels and official test folds."
    else:
        scores = [audit(bundle, run_id, retrained / f"run-{run_id}-predictions.csv") for run_id in RUN_IDS]
        report = json.loads((retrained / "retrain-audit.json").read_bytes())
        if report["results"] != {str(score["run_id"]): score for score in scores}:
            raise ValueError("The live predictions differ from the saved Weka audit.")
        label = "OpenML-CC18 task 3, locally retrained Weka flows for runs 28 and 78"
        provenance = "Compared both new Weka predictions to the frozen public runs, original labels and official test folds."
    errors = [set(score["error_row_ids"]) for score in scores]
    splits, _ = arff.loadarff(bundle / "splits.arff")
    cases = sorted((int(row["rowid"]), int(row["fold"])) for row in splits if row["type"] == b"TEST")
    stream = StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    columns = ["run28_correct", "run78_correct", "outcomes_agree"]
    writer.writerow(["row_id", "fold", *columns])
    mismatches = Counter()
    for row_id, fold in cases:
        a, b = (int(row_id not in failed) for failed in errors)
        writer.writerow([row_id, fold, a, b, int(a == b)])
        mismatches[fold] += a != b
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "paired-predictions.csv",
            "dataset_label": label,
            "source_url": "https://www.openml.org/t/3", "license_note": "Derived correctness flags only. "
            "OpenML data 3 attributes kr-vs-kp to Alen Shapiro, donated by Robert Holte.",
            "sample_unit": "One original task row in its official test fold.", "group_columns": ["fold"],
            "key_columns": ["row_id"], "numeric_columns": columns, "target_column": None, "target_unit": None,
            "missing_tokens": [""], "delimiter": ",",
            "provenance": {"origin_sha256": fingerprint(scores),
                           "description": provenance + " Zero means incorrect or disagreeing, according to the column."}}
    workbench = LocalWorkbench(workspace)
    created = workbench.create({"request_id": "openml-chess-intake", "goal": "Locate disagreements between two "
                                + ("public chess prediction runs" if retrained is None else "locally retrained Weka flows")
                                + " across the ten official test folds.",
                                "max_tool_calls": 2, "budget_ref": "local:openml-chess",
                                "input": {"file_name": spec["file"], "csv_base64": b64encode(stream.getvalue().encode()).decode(),
                                          "spec_base64": b64encode(json.dumps(spec).encode()).decode()}})
    grant = {"request_id": "openml-chess-paired-audit", "project_id": created["project_id"],
             "expected_state_version": 0, "max_actions": 2,
             "allowed_methods": ["data.tabular-quality-audit", "data.grouped-quality-profile"],
             "source_receipt_sha256s": [], "reason": "When the initial audit finds zero correctness flags, "
             "inspect their distribution across the original test folds."}
    response = workbench.batch(grant)
    project, _ = workbench.binding()
    state = project.status()
    if [a["command"] for a in state["actions"]] != grant["allowed_methods"]:
        raise ValueError("The expected feedback-driven follow-up did not complete.")
    grouped = json.loads((project.root / state["actions"][1]["artifact"]).read_bytes())["tool_result"]["result"]
    groups = {g["group_id"]: g for g in grouped["groups"]}
    if len(groups) != len(mismatches):
        raise ValueError("Unexpected number of native groups.")
    for fold, disagreed in sorted(mismatches.items()):
        g = groups["group-" + fingerprint([str(fold)])]
        expected = [score["folds"][fold]["rows"] - score["folds"][fold]["correct"] for score in scores]
        zero_index = grouped["counts_order"].index("zero")
        if ([v[zero_index] for v in g["numeric_counts"]] != [*expected, disagreed]
                or g["rows"] != scores[0]["folds"][fold]["rows"]):
            raise ValueError(f"Native result differs from raw predictions for fold {fold}.")
    replay = workbench.batch(grant)
    if not replay["replayed"] or state != project.status():
        raise ValueError("Replaying the batch must preserve the two recorded actions.")
    disagreements = sum(mismatches.values())
    evidence = {} if retrained is None else attach_retraining(workbench, workspace, project, retrained, scores, disagreements)
    return {"project_id": created["project_id"], "status": response["status"], "groups_checked": len(groups),
            "rows": len(cases), "disagreements": disagreements, "disagreements_by_fold": dict(mismatches),
            "actions": [a["command"] for a in state["actions"]], "replay": replay["replayed"],
            "both_wrong": len(errors[0] & errors[1]), "only_run28_wrong": len(errors[0] - errors[1]),
            "only_run78_wrong": len(errors[1] - errors[0]), "budget": project.status()["budget"], **evidence}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--retrained", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.bundle, args.workspace, args.retrained), indent=2))


if __name__ == "__main__":
    main()
