"""Recompute an OpenML-CC18 chess run from its saved predictions, original labels and test folds."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from scipy.io import arff


def read_json(root, name, key):
    return json.loads((root / name).read_bytes())[key]


def index_value(value):
    if value != int(value) or value < 0:
        raise ValueError("Expected a non-negative integer row, repeat or fold.")
    return int(value)


def compare(root, run_id):
    suite = read_json(root, "study.json", "study")
    task = read_json(root, "task.json", "task")
    dataset = read_json(root, "dataset.json", "data_set_description")
    run = read_json(root, f"run-{run_id}.json", "run")
    task_id = str(task["task_id"])
    if (str(suite["id"]) != "99" or task_id != "3" or task_id not in suite["tasks"]["task_id"]
            or str(run["task_id"]) != task_id or str(run["run_id"]) != str(run_id)):
        raise ValueError("Run, task and study disagree.")
    source = next(item["data_set"] for item in task["input"] if item["name"] == "source_data")
    data_file = root / "data.arff"
    if (dataset["id"] != source["data_set_id"] or dataset["name"] != "kr-vs-kp"
            or hashlib.md5(data_file.read_bytes()).hexdigest() != dataset["md5_checksum"]):
        raise ValueError("Wrong version of the chess dataset.")
    data, _ = arff.loadarff(data_file)
    truth = data[source["target_feature"]]
    split_rows, _ = arff.loadarff(root / "splits.arff")
    expected = [(index_value(row["repeat"]), index_value(row["fold"]), index_value(row["rowid"]))
                for row in split_rows if row["type"] == b"TEST"]
    if (len(expected) != len(truth) or {i for _, _, i in expected} != set(range(len(truth)))
            or {(r, f) for r, f, _ in expected} != {(0, f) for f in range(10)}):
        raise ValueError("Expected one held-out appearance per case across ten test folds.")
    remaining = set(expected)
    prediction = next(item for item in run["output_data"]["file"] if item["name"] == "predictions")
    pred_file = root / Path(urlsplit(prediction["url"]).path).name
    predictions, _ = arff.loadarff(pred_file)
    counts, correct, errors = Counter(), Counter(), []
    classes = set(truth)
    for row in predictions:
        key = tuple(index_value(row[k]) for k in ("repeat", "fold", "row_id"))
        if key not in remaining:
            raise ValueError("Duplicate, off-fold or unexpected prediction.")
        remaining.remove(key)
        _, fold, case = key
        if truth[case] != row["correct"] or row["prediction"] not in classes:
            raise ValueError("Prediction labels disagree with the original dataset.")
        counts[fold] += 1
        if truth[case] == row["prediction"]:
            correct[fold] += 1
        else:
            errors.append(case)
    if remaining:
        raise ValueError("Missing predictions for one or more test cases.")
    published = {int(e["fold"]) if "fold" in e else None: float(e["value"])
                 for e in run["output_data"]["evaluation"] if e["name"] == "predictive_accuracy"
                 and ("repeat" not in e or e["repeat"] == "0")}
    by_fold = [{"fold": f, "rows": counts[f], "correct": correct[f], "accuracy": correct[f] / counts[f],
                "published": published[f]} for f in sorted(counts)]
    total = sum(correct.values())
    score = total / len(truth)
    if any(abs(r["accuracy"] - r["published"]) > 0.00000051 for r in by_fold) or abs(score - published[None]) > 0.00000051:
        raise ValueError("Accuracy differs from the published six-decimal score.")
    return {"study_id": 99, "task_id": 3, "run_id": run_id, "flow": run["flow_name"], "rows": len(truth),
            "correct": total, "accuracy": score, "published": published[None], "folds": by_fold,
            "error_row_ids": sorted(errors), "predictions_url": prediction["url"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--run-id", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = compare(args.bundle, args.run_id)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(f"{result['flow']}: {result['correct']}/{result['rows']} = {result['accuracy']:.8f}")


if __name__ == "__main__":
    main()
