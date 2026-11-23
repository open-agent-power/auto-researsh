"""Retrain the two recorded Weka flows on OpenML's frozen ten-fold chess task."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
from os import pathsep
from pathlib import Path
from shlex import split
import subprocess
from urllib.parse import urlsplit

from scipy.io import arff

from recompute_openml_chess import compare, index_value, read_json
from workbench_evidence_requests import save


WEKA_SHA = "6b33e02f5959a293b2a9b589f74e33eb9260ae4f06c2934357aaa269563eaefd"
SPLIT_SHA = "a0886aee707c3c319627ab4a66be5bf88bb126c4a606dd19a8f67eb96636cd47"
DATA_SHA = "b22a8a12bd40648400b000bad0545683b8ecd33ac84f2c265dd5c309c832fd69"
WEKA_URL = "https://sourceforge.net/projects/weka/files/weka-3-7/3.7.10/weka-3-7-10-monolithic.jar/download"
RUN_IDS = (28, 78)


def audit(bundle, run_id, predictions):
    reference_score = compare(bundle, run_id)
    run = read_json(bundle, f"run-{run_id}.json", "run")
    reference_file = next(entry["url"] for entry in run["output_data"]["file"] if entry["name"] == "predictions")
    source = bundle / Path(urlsplit(reference_file).path).name
    published, _ = arff.loadarff(source)
    expected = {(index_value(row["fold"]), index_value(row["row_id"])): row for row in published}
    tested, correct, different, errors = Counter(), Counter(), [], []
    largest_delta = 0.0
    with predictions.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            fold, row_id = int(row["fold"]), int(row["row_id"])
            ref = expected.pop((fold, row_id))
            truth, predicted = row["truth"], row["prediction"]
            if truth != ref["correct"].decode() or predicted not in {"won", "nowin"}:
                raise ValueError("The rebuilt task uses unexpected labels.")
            probabilities = [float(row[f"confidence_{label}"]) for label in ("won", "nowin")]
            if not all(0.0 <= value <= 1.0 for value in probabilities) or abs(sum(probabilities) - 1.0) > 1e-12:
                raise ValueError("Weka produced an invalid binary distribution.")
            largest_delta = max(largest_delta, *(abs(value - float(ref[f"confidence.{label}"]))
                                                 for value, label in zip(probabilities, ("won", "nowin"), strict=True)))
            tested[fold] += 1
            correct[fold] += int(predicted == truth)
            if predicted != truth:
                errors.append(row_id)
            if predicted != ref["prediction"].decode():
                different.append(row_id)
    if expected or len(tested) != 10 or sum(tested.values()) != reference_score["rows"]:
        raise ValueError("The rebuilt predictions do not cover the official folds.")
    total = sum(correct.values())
    return {"run_id": run_id, "rows": sum(tested.values()), "correct": total, "accuracy": total / sum(tested.values()),
            "folds": [{"fold": fold, "rows": tested[fold], "correct": correct[fold]} for fold in sorted(tested)],
            "error_row_ids": sorted(errors), "label_differences": sorted(different), "max_probability_delta": largest_delta,
            "within_published_probability_precision": largest_delta <= 0.00000051,
            "source_predictions_sha256": sha256(source.read_bytes()).hexdigest(),
            "retrained_predictions_sha256": sha256(predictions.read_bytes()).hexdigest()}


def train(bundle, jar, output):
    bundle, jar, output = (path.resolve() for path in (bundle, jar, output))
    for path, digest in ((jar, WEKA_SHA), (bundle / "data.arff", DATA_SHA), (bundle / "splits.arff", SPLIT_SHA)):
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Expected the fixed training input: {path}")
    runner = Path(__file__).with_name("OpenmlWeka.java")
    output.mkdir()
    classes, home = output / "classes", output / "weka-home"
    classes.mkdir()
    home.mkdir()
    subprocess.run(["javac", "-cp", str(jar), "-d", str(classes), str(runner)], check=True, cwd=output, timeout=45)
    args_by_run, summaries = {}, {}
    for run_id in RUN_IDS:
        run = read_json(bundle, f"run-{run_id}.json", "run")
        flow = read_json(bundle, f"flow-{run['flow_id']}.json", "flow")
        classifier, *options = split(run["setup_string"])
        if options and options[0] == "--":
            options = options[1:]
        args_by_run[str(run_id)] = {"classifier": classifier, "options": options, "flow": flow["external_version"]}
        with (output / f"run-{run_id}-predictions.csv").open("xb") as predictions, (output / f"run-{run_id}-weka.log").open("xb") as log:
            subprocess.run(["java", f"-Duser.home={home}", "-cp", f"{classes}{pathsep}{jar}", "OpenmlWeka",
                            str(bundle / "data.arff"), str(bundle / "splits.arff"), classifier, *options],
                           stdout=predictions, stderr=log, cwd=output, check=True, timeout=80)
        upstream_runtime, revision = flow["external_version"].removeprefix("Weka_").split("_")
        actual_runtime = (output / f"run-{run_id}-weka.log").read_text(encoding="utf-8")
        if f"weka={upstream_runtime} classifier={classifier} revision={revision}" not in actual_runtime:
            raise ValueError("The invoked classifier revision does not match the OpenML flow.")
        summaries[str(run_id)] = audit(bundle, run_id, output / f"run-{run_id}-predictions.csv")
    save(output / "retrain-audit.json", {"study_id": 99, "task_id": 3, "data_sha256": DATA_SHA,
         "splits_sha256": SPLIT_SHA, "weka_url": WEKA_URL, "weka_sha256": WEKA_SHA, "java_source_sha256": sha256(runner.read_bytes()).hexdigest(),
         "configs": args_by_run, "results": summaries})
    for score in summaries.values():
        print(score["run_id"], score["correct"], score["rows"], len(score["label_differences"]), score["max_probability_delta"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bundle", "jar", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    train(args.bundle, args.jar, args.output)
