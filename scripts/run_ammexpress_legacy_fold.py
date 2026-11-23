"""Exercise the pinned old Automatminer MatPipe on official Matbench steels fold 0."""

import argparse
import gzip
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import socket
from statistics import mean
from time import perf_counter


TARGET = "yield strength"
FOLD = "fold_0"
DATA_SHA = "473bc4957b2ea5e6465aef84bc29bb48ac34db27d69ea4ec5f508745c6fae252"
FOLDS_SHA = "94c17bc3dac32c67d33d69289927a5fec174497e74bbc47293e23d3d147e9a6d"
WHEEL_SHA = "2014f6c8fd07438df914f71a7da466d948730b4643a68f7730626e1c9e07830b"
VERSIONS = {"automatminer": "1.0.3.20200727", "scikit-learn": "0.22.2", "pymatgen": "2020.1.28",
            "matminer": "0.6.2", "TPOT": "0.11.0", "skrebate": "0.6", "PyYAML": "5.1.2",
            "numpy": "1.18.5", "scipy": "1.4.1", "pandas": "1.0.5"}
SEARCH = {"max_time_mins": 0.5, "max_eval_time_mins": 0.1, "random_state": 20261123,
          "scoring": "neg_mean_absolute_error", "disable_update_check": True}


def save(path, data):
    with path.open("x", encoding="utf-8") as target:
        json.dump(data, target, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        target.write("\n")


def inputs(data_path, folds_path):
    data, folds = data_path.read_bytes(), folds_path.read_bytes()
    if sha256(data).hexdigest() != DATA_SHA or sha256(folds).hexdigest() != FOLDS_SHA:
        raise ValueError("Use the frozen Matbench dataset and official fold archive.")
    data = json.loads(gzip.decompress(data))
    fold = json.loads(folds)["splits"]["matbench_steels"][FOLD]
    ids = [f"mb-steels-{index + 1:03d}" for index in data["index"]]
    if (data["columns"] != ["composition", TARGET] or len(ids) != 312
            or len(fold["train"]) != 249 or len(fold["test"]) != 63
            or set(fold["train"]).intersection(fold["test"]) or set(fold["train"] + fold["test"]) != set(ids)):
        raise RuntimeError("The original fold population changed.")
    plan = {"dataset_sha256": DATA_SHA, "folds_sha256": FOLDS_SHA, "released_wheel_sha256": WHEEL_SHA,
            "versions": VERSIONS, "preset": "express", "n_jobs": 1, "fold": FOLD,
            "train_ids": fold["train"], "test_ids": fold["test"], "bounded_search_overrides": SEARCH,
            "scope": "One official fold and one shortened search. Excludes a rerun of the published 24-hour protocol."}
    return data, ids, fold, plan


def run(data_path, folds_path, freeze, output):
    data, ids, fold, plan = inputs(data_path, folds_path)
    if json.loads(freeze.read_bytes()) != plan or {name: version(name) for name in VERSIONS} != VERSIONS:
        raise ValueError("The fit must use the predeclared fold, original libraries, and bounded search.")
    output.mkdir()
    outbound = []

    def no_network(_socket, address):
        outbound.append(str(address))
        raise RuntimeError("Network connections are outside this local benchmark.")

    socket.socket.connect = no_network
    import numpy as np
    import pandas as pd
    from automatminer import MatPipe

    all_rows = pd.DataFrame(data["data"], columns=data["columns"], index=ids)
    train = all_rows.loc[fold["train"]].copy()
    holdout_inputs = all_rows.loc[fold["test"], ["composition"]].copy()
    np.random.seed(SEARCH["random_state"])
    pipe = MatPipe.from_preset("express", n_jobs=1)
    defaults = dict(pipe.learner.tpot_kwargs)
    if defaults["max_time_mins"] != 60 or defaults["population_size"] != 20 or defaults["cv"] != 5:
        raise RuntimeError("Unexpected released express preset.")
    pipe.learner.tpot_kwargs.update(SEARCH)

    for stage in ("autofeaturizer", "cleaner", "reducer"):
        component = getattr(pipe, stage)
        original = component.fit_transform

        def observed_transform(frame, target, original=original, stage=stage):
            start = perf_counter()
            result = original(frame, target)
            save(output / (stage + ".json"), {"stage": stage, "rows": len(result), "columns": list(result.columns),
                                              "seconds": perf_counter() - start})
            return result

        component.fit_transform = observed_transform

    start = perf_counter()
    pipe.fit(train, TARGET)
    fit_elapsed = perf_counter() - start
    predictions = pipe.predict(holdout_inputs)[f"{TARGET} predicted"].tolist()
    if len(predictions) != len(fold["test"]) or not np.all(np.isfinite(predictions)) or outbound:
        raise RuntimeError("Held-out output coverage or network scope changed.")
    rows = [{"id": identifier, "predicted_mpa": float(predicted), "observed_mpa": float(all_rows.loc[identifier, TARGET])}
            for identifier, predicted in zip(fold["test"], predictions)]
    if pipe.learner.tpot_kwargs["scoring"] != "neg_mean_absolute_error":
        raise RuntimeError("The training selection objective changed.")
    result = {"plan_sha256": sha256(freeze.read_bytes()).hexdigest(), "test_rows": len(rows),
              "fit_seconds": fit_elapsed, "heldout_mae_mpa": mean(abs(row["predicted_mpa"] - row["observed_mpa"]) for row in rows),
              "best_pipeline": str(pipe.learner.best_pipeline), "number_of_features": len(pipe.learner.features),
              "evaluated_individuals": len(pipe.learner.backend.evaluated_individuals_),
              "released_preset_before_overrides": defaults, "applied_search_overrides": SEARCH,
              "external_connection_attempts": len(outbound), "model_api_calls": 0}
    save(output / "predictions.json", rows)
    save(output / "result.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("freeze", "run"))
    for name in ("data", "folds", "freeze"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.phase == "freeze":
        save(args.freeze, inputs(args.data, args.folds)[3])
    elif args.output is None:
        parser.error("--output is required for a bounded run")
    else:
        run(args.data, args.folds, args.freeze, args.output)
