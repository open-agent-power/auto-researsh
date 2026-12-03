"""Recompute Matbench steels published scores with the pinned official scorer."""

import gzip
from hashlib import sha256
from importlib.metadata import version
import json
from math import isclose, isfinite, sqrt
from pathlib import Path
from statistics import mean, pstdev


COMMIT = "2d69448adcdad77c074ffb87619e17ac14366f39"
HASHES = {
    "data": "473bc4957b2ea5e6465aef84bc29bb48ac34db27d69ea4ec5f508745c6fae252",
    "folds": "94c17bc3dac32c67d33d69289927a5fec174497e74bbc47293e23d3d147e9a6d",
    "published": "5183c48af21875f9cba5e8b46e153ef74d22ae0a012bfadfe1203173da2f7f76",
    "scorer": "f791263c675c45b6938c78d856676a6821ac6879526bc9aca7d82523303c3414",
}
NAME = "matbench_steels"


def read(path, key, zipped=False):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != HASHES[key]:
        raise ValueError(f"The pinned {key} changed: {path}")
    return json.loads(gzip.decompress(raw) if zipped else raw)


def official_backend(folds):
    """Check the optional installed scorer before live execution or admission."""
    from matbench import data_ops
    from matbench.metadata import mbv01_validation

    if sha256(Path(data_ops.__file__).read_bytes()).hexdigest() != HASHES["scorer"]:
        raise ValueError("Use the original scoring module from the pinned Matbench source.")
    if folds != mbv01_validation.splits[NAME]:
        raise ValueError("The sealed dataset, installed folds and archived benchmark differ.")
    versions = {name: version(name) for name in ("matbench", "matminer", "numpy", "scikit-learn")}
    return data_ops, versions


def score(dataset, folds, published):
    data_ops, versions = official_backend(folds)
    if (dataset["columns"] != ["composition", "yield strength"] or len(dataset["data"]) != 312
            or dataset["index"] != list(range(312)) or published["benchmark_name"] != "matbench_v0.1"
            or set(folds) != {f"fold_{i}" for i in range(5)}):
        raise ValueError("The sealed dataset, installed folds and archived benchmark differ.")
    # Matbench supplies mb-steels-001..312 using the original integer index plus one.
    truth = {f"mb-steels-{i+1:03d}": row[1] for i, row in zip(dataset["index"], dataset["data"])}
    if not all(isfinite(value) and value > 1e-5 for value in truth.values()):
        raise ValueError("Expected finite positive yield strengths for the independent MAPE check.")
    saved = published["tasks"][NAME]["results"]
    seen, cases, statistics = set(), [], {}
    for name, split in sorted(folds.items()):
        train, test = set(split["train"]), split["test"]
        test_ids = set(test)
        predictions = saved[name]["data"]
        if (train & test_ids or train | test_ids != truth.keys() or seen & test_ids
                or predictions.keys() != test_ids or len(test) != len(test_ids)):
            raise ValueError(f"The official fold and published prediction identities differ: {name}")
        seen.update(test)
        ys, ps = [truth[key] for key in test], [predictions[key] for key in test]
        errors = [abs(y-p) for y, p in zip(ys, ps)]
        independent = {"mae": mean(errors), "rmse": sqrt(mean(x*x for x in errors)),
                       "max_error": max(errors), "mape": mean(x/y for x, y in zip(errors, ys))}
        official = {key: float(value) for key, value in data_ops.score_array(ys, ps, "regression").items()}
        for metric, value in official.items():
            if not (isclose(value, independent[metric], rel_tol=1e-12, abs_tol=1e-12)
                    and isclose(value, saved[name]["scores"][metric], rel_tol=1e-12, abs_tol=1e-12)):
                raise RuntimeError(f"Official, published and independent scores differ at {name}.{metric}")
        statistics[name] = {"test_rows": len(test), "scores": official}
        cases.extend({"fold": name, "row_id": key, "yield_strength_mpa": y,
                      "published_prediction_mpa": p, "absolute_error_mpa": error}
                     for key, y, p, error in zip(test, ys, ps, errors))
    if seen != truth.keys():
        raise RuntimeError("The official held-out folds must cover the entire dataset once.")

    metrics = {key: [fold["scores"][key] for fold in statistics.values()] for key in official}
    summary = {"upstream_commit": COMMIT, "hashes": HASHES, "upstream_run_version": published["version"],
               "benchmark": published["benchmark_name"], "name": NAME, "algorithm": "AMMExpress v2020",
               "versions": versions,
               "rows": len(cases), "folds": statistics,
               "aggregates": {key: {"mean": mean(values), "std": pstdev(values), "max": max(values)}
                              for key, values in metrics.items()}, "verified_scores": 4 * len(folds),
               "worst_rows": sorted(cases, key=lambda row: -row["absolute_error_mpa"])[:5],
               "training_runs": 0}
    return summary, cases
