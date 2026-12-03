"""Test a train-only composition support flag on the official Matbench steels folds."""

import argparse
import csv
import json
from pathlib import Path
from statistics import mean
import sys

from run_matbench_steels_official import HASHES, NAME, read

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


NEIGHBORS = 5
TRAIN_QUANTILE = 0.8
TAIL_FRACTION = 0.1


def execute(data_path, folds_path, published_path, output):
    import numpy as np
    from matbench.data_ops import score_array
    from sklearn.neighbors import KNeighborsRegressor
    from autoresearch.datasets import _parse_composition

    dataset = read(data_path, "data", zipped=True)
    folds = read(folds_path, "folds")["splits"][NAME]
    original = read(published_path, "published", zipped=True)["tasks"][NAME]["results"]
    row_ids = {f"mb-steels-{i + 1:03d}": i for i in dataset["index"]}
    x = np.stack([_parse_composition(row[0]) for row in dataset["data"]])
    y = np.asarray([row[1] for row in dataset["data"]])
    output.mkdir(parents=True)
    design = {"data_sha256": HASHES["data"], "splits_sha256": HASHES["folds"],
              "baseline": {"algorithm": "KNeighborsRegressor", "neighbors": NEIGHBORS,
                           "weights": "uniform", "metric": "manhattan", "features": "normalized atomic fractions"},
              "flag": {"distance": "closest train row in normalized composition space",
                       "threshold": "quantile of each train row's nearest other train row",
                       "quantile": TRAIN_QUANTILE},
              "evaluation_tail": TAIL_FRACTION}
    (output / "design.json").write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    cases, by_fold = [], {}
    for name, split in sorted(folds.items()):
        if set(split["test"]) & set(split["train"]) or len(split["test"]) + len(split["train"]) != len(x):
            raise ValueError(f"Invalid saved train/test identity: {name}")
        train, test = ([row_ids[item] for item in split[key]] for key in ("train", "test"))
        model = KNeighborsRegressor(n_neighbors=NEIGHBORS, weights="uniform", metric="manhattan", algorithm="brute", n_jobs=1)
        model.fit(x[train], y[train])
        train_distance, _ = model.kneighbors(n_neighbors=1)
        cutoff = float(np.quantile(train_distance[:, 0], TRAIN_QUANTILE))
        test_distance, _ = model.kneighbors(x[test], n_neighbors=1)
        predicted = model.predict(x[test])
        official = [original[name]["data"][row_id] for row_id in split["test"]]
        by_fold[name] = {"threshold": cutoff, "test_rows": len(test),
                         "knn_scores": {key: float(value) for key, value in score_array(y[test], predicted, "regression").items()}}
        for row_id, distance, actual, amm, knn in zip(split["test"], test_distance[:, 0], y[test], official, predicted):
            cases.append({"fold": name, "row_id": row_id, "nearest_train_distance": float(distance),
                          "above_train_threshold": bool(distance > cutoff),
                          "yield_mpa": float(actual), "amm_prediction_mpa": float(amm), "knn_prediction_mpa": float(knn),
                          "amm_absolute_error_mpa": float(abs(actual - amm)),
                          "knn_absolute_error_mpa": float(abs(actual - knn))})
    if len(cases) != len(row_ids) or {case["row_id"] for case in cases} != row_ids.keys():
        raise RuntimeError("The support check must score each official test row once.")

    def compare(error):
        flagged = [case[error] for case in cases if case["above_train_threshold"]]
        unflagged = [case[error] for case in cases if not case["above_train_threshold"]]
        top_count = round(len(cases) * TAIL_FRACTION)
        top = sorted(cases, key=lambda case: (-case[error], case["row_id"]))[:top_count]
        return {"flagged_count": len(flagged), "unflagged_count": len(unflagged),
                "flagged_mae_mpa": mean(flagged), "unflagged_mae_mpa": mean(unflagged),
                "flagged_top_errors": sum(case["above_train_threshold"] for case in top), "top_error_count": top_count}

    result = {"rows": len(cases), "knn_fit_count": len(by_fold), "folds": by_fold,
              "mean_fold_knn_mae_mpa": mean(fold["knn_scores"]["mae"] for fold in by_fold.values()),
              "amm": compare("amm_absolute_error_mpa"), "knn": compare("knn_absolute_error_mpa")}
    with (output / "support-by-row.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(cases[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(cases)
    (output / "support-result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("data", "folds", "published", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    result = execute(args.data, args.folds, args.published, args.output)
    print(json.dumps({key: result[key] for key in ("rows", "mean_fold_knn_mae_mpa", "amm", "knn")}, indent=2))
