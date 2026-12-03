"""Execute the pinned Fairlearn gallery example with the official UCI file staged locally."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
from importlib.metadata import version
import json
from math import isclose
import os
from pathlib import Path
import runpy
from unittest.mock import patch


COMMIT = "2fa7fec1eb2bb3b1adb34d8e41061a1940539533"
EXAMPLE_SHA = "5a2bf7eec1c91ca8963b8cacfb0bbaf9caf41a5533d5b853015875ecfcc1e3dc"
DATA_SHA = "30c6be3abd8dcfd3e6096c828bad8c2f011238620f5369220bd60cfc82700933"
LEGACY_URL = ("http://archive.ics.uci.edu/ml/machine-learning-databases/00350/"
              "default%20of%20credit%20card%20clients.xls")


def audit(output):
    predictions = output / "test-predictions.csv"
    original = json.loads((output / "metrics.json").read_bytes())
    if sha256(predictions.read_bytes()).hexdigest() != original["predictions_sha256"]:
        raise ValueError("Saved predictions differ from the original metric receipt.")
    with predictions.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    groups = sorted({row["group"] for row in rows})
    if (len(rows) != original["test_rows"] or len({row["source_row"] for row in rows}) != len(rows)
            or dict(Counter(row["group"] for row in rows)) != original["group_counts"]):
        raise ValueError("Saved row IDs, class groups or lengths differ from the receipt.")

    def compute(subset, method):
        counts = Counter((row["label"], row[method]) for row in subset)
        if not set(counts) <= {("0", "0"), ("0", "1"), ("1", "0"), ("1", "1")}:
            raise ValueError("Expected binary labels and predictions.")
        tn, fp, fn, tp = (counts[key] for key in (("0", "0"), ("0", "1"), ("1", "0"), ("1", "1")))
        fpr, fnr = fp / (tn + fp), fn / (fn + tp)
        return {"balanced_accuracy": 1 - (fpr + fnr) / 2,
                "false_positive_rate": fpr, "false_negative_rate": fnr}, {"tn": tn, "fp": fp, "fn": fn, "tp": tp}

    comparisons = {}
    for method, expected in original["metrics"].items():
        overall, counts = compute(rows, method)
        by_group, group_counts = {}, {}
        for group in groups:
            by_group[group], group_counts[group] = compute([row for row in rows if row["group"] == group], method)
        difference = {key: max(metrics[key] for metrics in by_group.values()) -
                      min(metrics[key] for metrics in by_group.values()) for key in overall}
        odds = max(difference["false_positive_rate"], difference["false_negative_rate"])
        for kind, actual in {"overall": overall, "difference": difference}.items():
            for name, value in actual.items():
                if not isclose(value, expected[kind][name], abs_tol=1e-12):
                    raise RuntimeError(f"Independent metric differs: {method}.{kind}.{name}")
        for group, metrics in by_group.items():
            for name, value in metrics.items():
                if not isclose(value, expected["by_group"][group][name], abs_tol=1e-12):
                    raise RuntimeError(f"Independent metric differs: {method}.{group}.{name}")
        if not isclose(odds, expected["equalized_odds_difference"], abs_tol=1e-12):
            raise RuntimeError(f"Independent equalized odds differs: {method}")
        comparisons[method] = {"overall": counts, "by_group": group_counts}
    result = {"test_rows": len(rows), "predictions_sha256": original["predictions_sha256"],
              "all_metrics_agree": True, "confusion_counts": comparisons}
    (output / "audit.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def execute(example, data, output):
    if sha256(example.read_bytes()).hexdigest() != EXAMPLE_SHA or sha256(data.read_bytes()).hexdigest() != DATA_SHA:
        raise ValueError("The example or UCI spreadsheet differs from its frozen identity.")
    os.environ.update({"MPLBACKEND": "Agg", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
    import pandas as pd

    read_excel = pd.read_excel
    inputs = []

    def local_excel(io, *args, **kwargs):
        if io != LEGACY_URL:
            raise ValueError("Unexpected workbook request from the pinned example.")
        frame = read_excel(data, *args, **kwargs)
        inputs.append({"url": io, "rows": len(frame), "columns": len(frame.columns)})
        return frame

    output.mkdir(parents=True)
    with patch.object(pd, "read_excel", local_excel):
        run = runpy.run_path(str(example))
    if inputs != [{"url": LEGACY_URL, "rows": 30000, "columns": 25}]:
        raise RuntimeError("The original example must read exactly one official UCI workbook.")

    metrics = run["metrics_to_report"]
    variants = {
        "unmitigated": ("metricframe_unmitigated", "Y_pred", "equalized_odds_unmitigated"),
        "threshold_optimizer": ("metricframe_postprocess", "postprocess_pred", "eq_odds_postprocess"),
        "exponentiated_gradient": ("metricframe_inprocess", "y_pred_inprocess", "eq_odds_inprocess"),
    }
    truth, groups = run["y_test"], run["A_test"]
    if len(truth) != 10500 or not truth.index.equals(groups.index):
        raise RuntimeError("The gallery test rows or group alignment changed.")
    predictions = pd.DataFrame({"source_row": truth.index, "label": truth.values, "group": groups.values})
    result = {}
    for key, (frame_name, prediction_name, odds_name) in variants.items():
        frame = run[frame_name]
        predictions[key] = run[prediction_name]
        result[key] = {"overall": frame.overall[metrics].to_dict(),
                       "by_group": frame.by_group[metrics].to_dict(orient="index"),
                       "difference": frame.difference()[metrics].to_dict(),
                       "equalized_odds_difference": float(run[odds_name])}

    predictions.to_csv(output / "test-predictions.csv", index=False, lineterminator="\n")
    fitted_model = run["best_model"]
    report = {
        "commit": COMMIT, "example_sha256": EXAMPLE_SHA, "data_sha256": DATA_SHA,
        "versions": {name: version(name) for name in
                     ("fairlearn", "lightgbm", "numpy", "scipy", "scikit-learn", "pandas", "matplotlib", "xlrd")},
        "input": inputs[0], "seed": run["rand_seed"], "test_rows": len(predictions),
        "group_counts": predictions["group"].value_counts().to_dict(),
        "resampled_training_rows": len(run["y_train"]),
        "unmitigated_roc_auc": float(run["roc_auc_score"](truth, run["Y_pred_proba"])),
        "selected_inner_model": {"epsilon": float(fitted_model["epsilon"]), "index": int(fitted_model["index"])},
        "predictions_sha256": sha256((output / "test-predictions.csv").read_bytes()).hexdigest(),
        "metrics": result,
    }
    (output / "metrics.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    audit(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--example", type=Path)
    parser.add_argument("--data", type=Path)
    args = parser.parse_args()
    if (args.example is None) != (args.data is None):
        parser.error("--example and --data must be supplied together")
    if args.example:
        execute(args.example, args.data, args.output)
    else:
        audit(args.output)
