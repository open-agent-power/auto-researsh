"""Reuse the Fairlearn credit example methods with validation-only selection."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path

from run_fairlearn_credit_example import COMMIT, DATA_SHA, audit


SEED = 1234
EPSILONS = (0.01, 0.02)
TOLERANCE = 0.015


def save(path, document):
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def execute(data, original, output, split_seed=None):
    os.environ.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
    import pandas as pd
    from sklearn.model_selection import train_test_split

    source_metrics = json.loads((original / "metrics.json").read_bytes())
    source_prediction_path = original / "test-predictions.csv"
    if (sha256(data.read_bytes()).hexdigest() != DATA_SHA or source_metrics["data_sha256"] != DATA_SHA
            or source_metrics["commit"] != COMMIT
            or sha256(source_prediction_path.read_bytes()).hexdigest() != source_metrics["predictions_sha256"]):
        raise ValueError("The UCI workbook or original test-row receipt changed.")
    versions = {name: version(name) for name in source_metrics["versions"]}
    if versions != source_metrics["versions"]:
        raise ValueError("Use the same package versions as the original example.")
    frame = pd.read_excel(data, header=1).rename(columns={"PAY_0": "PAY_1", "default payment next month": "default"})
    features = frame.drop(columns=["ID", "default", "SEX"])
    labels = frame["default"]
    groups = frame["SEX"].map({1: "male", 2: "female"})
    if split_seed is None:
        # The gallery's test rows are reused by identity only.
        test = pd.read_csv(source_prediction_path, usecols=["source_row"])["source_row"].tolist()
    else:
        _, test = train_test_split(frame.index.tolist(), test_size=0.35, random_state=split_seed, stratify=labels)
    development = frame.index.difference(test).tolist()
    train, validation = train_test_split(development, test_size=0.2,
                                         random_state=SEED if split_seed is None else split_seed,
                                         stratify=labels.loc[development])
    if len(test) != 10500 or len(set(test)) != len(test) or len(train) != 15600 or len(validation) != 3900:
        raise ValueError("The disjoint original test, fitting or validation population changed.")
    positives = labels.loc[train].loc[lambda part: part.eq(1)].index
    negatives = labels.loc[train].loc[lambda part: part.eq(0)]
    sample = positives.union(negatives.sample(n=len(positives), random_state=SEED).index)
    output.mkdir(parents=True)
    design = {"source_sha256": DATA_SHA, "upstream_commit": COMMIT, "seed": SEED,
              "upstream_test_predictions_sha256": source_metrics["predictions_sha256"],
              "predictors": list(features.columns), "training_ids": train, "fit_ids": sample.tolist(),
              "validation_ids": validation, "test_ids": test, "epsilons": list(EPSILONS),
              "validation_balanced_accuracy_tolerance": TOLERANCE}
    if split_seed is not None:
        design["split_seed"] = split_seed
    save(output / "design.json", design)
    evaluate_holdout(features, labels, groups, sample, validation, test, ["EDUCATION", "MARRIAGE"],
                     output, {"commit": COMMIT, "data_sha256": DATA_SHA, "versions": versions})


def evaluate_holdout(features, labels, groups, sample, validation, test, categorical, output, source_metadata):
    """Fit on the training subset, select on validation, and audit the test predictions."""
    import lightgbm as lgb
    import pandas as pd
    from fairlearn.metrics import MetricFrame, equalized_odds_difference, false_negative_rate, false_positive_rate
    from fairlearn.postprocessing import ThresholdOptimizer
    from fairlearn.reductions import EqualizedOdds, ExponentiatedGradient
    from sklearn.compose import ColumnTransformer
    from sklearn.metrics import balanced_accuracy_score
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    def make_estimator():
        encode = ColumnTransformer([("categories", OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                                     categorical)], remainder="passthrough").set_output(transform="pandas")
        estimator = lgb.LGBMClassifier(objective="binary", metric="auc", learning_rate=0.03, num_leaves=10,
                                       max_depth=3, random_state=SEED, n_jobs=1, verbose=-1)
        return Pipeline([("encode", encode), ("scale", StandardScaler().set_output(transform="pandas")),
                         ("classifier", estimator)])

    fit_x, fit_y, fit_g = features.loc[sample], labels.loc[sample], groups.loc[sample]
    val_x, val_y, val_g = features.loc[validation], labels.loc[validation], groups.loc[validation]
    base = make_estimator().fit(fit_x, fit_y)
    threshold = ThresholdOptimizer(estimator=base, constraints="equalized_odds", objective="balanced_accuracy_score",
                                   prefit=True, predict_method="predict_proba").fit(fit_x, fit_y, sensitive_features=fit_g)

    def score(predicted):
        return {"balanced_accuracy": float(balanced_accuracy_score(val_y, predicted)),
                "equalized_odds_difference": float(equalized_odds_difference(val_y, predicted, sensitive_features=val_g))}

    val_scores = {"unmitigated": score(base.predict(val_x)),
                  "threshold_optimizer": score(threshold.predict(val_x, sensitive_features=val_g, random_state=SEED))}
    floor = val_scores["unmitigated"]["balanced_accuracy"] - TOLERANCE

    def tradeoff(result):
        return result["equalized_odds_difference"], -result["balanced_accuracy"]

    candidates, fitted = [], []
    for epsilon in EPSILONS:
        gradient = ExponentiatedGradient(estimator=make_estimator(), sample_weight_name="classifier__sample_weight",
                                          constraints=EqualizedOdds(difference_bound=epsilon))
        gradient.fit(fit_x, fit_y, sensitive_features=fit_g)
        for index, model in enumerate(gradient.predictors_):
            candidates.append({"epsilon": epsilon, "index": index, **score(model.predict(val_x))})
            fitted.append(model)
    eligible = [i for i, item in enumerate(candidates) if item["balanced_accuracy"] >= floor]
    chosen_inner = (min(eligible, key=lambda i: tradeoff(candidates[i])) if eligible
                    else max(range(len(candidates)), key=lambda i: candidates[i]["balanced_accuracy"]))
    inner = fitted[chosen_inner]
    val_scores["exponentiated_gradient"] = candidates[chosen_inner]
    eligible_arms = [arm for arm, result in val_scores.items() if result["balanced_accuracy"] >= floor]
    chosen_arm = min(eligible_arms, key=lambda arm: tradeoff(val_scores[arm]))
    save(output / "validation.json", {"floor": floor, "arms": val_scores, "inner_candidates": candidates,
                                      "eligible_inner_count": len(eligible), "selected_arm": chosen_arm,
                                      "selected_inner": candidates[chosen_inner]})

    test_x, test_y, test_g = features.loc[test], labels.loc[test], groups.loc[test]
    predictions = pd.DataFrame({"source_row": test, "label": test_y.values, "group": test_g.values,
                                "unmitigated": base.predict(test_x),
                                "threshold_optimizer": threshold.predict(test_x, sensitive_features=test_g, random_state=SEED),
                                "exponentiated_gradient": inner.predict(test_x)})
    metrics = {"balanced_accuracy": balanced_accuracy_score, "false_positive_rate": false_positive_rate,
               "false_negative_rate": false_negative_rate}
    result = {}
    for arm in val_scores:
        grouped = MetricFrame(metrics=metrics, y_true=test_y, y_pred=predictions[arm], sensitive_features=test_g)
        result[arm] = {"overall": grouped.overall.to_dict(), "by_group": grouped.by_group.to_dict(orient="index"),
                       "difference": grouped.difference().to_dict(),
                       "equalized_odds_difference": float(equalized_odds_difference(
                           test_y, predictions[arm], sensitive_features=test_g))}
    predictions.to_csv(output / "test-predictions.csv", index=False, lineterminator="\n")
    save(output / "metrics.json", {**source_metadata,
                                    "seed": SEED, "test_rows": len(test), "group_counts": test_g.value_counts().to_dict(),
                                    "fitting_rows": len(sample), "validation_rows": len(validation), "selected_arm": chosen_arm,
                                    "predictions_sha256": sha256((output / "test-predictions.csv").read_bytes()).hexdigest(),
                                    "metrics": result})
    audit(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("data", "original", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--split-seed", type=int, help="Redraw both splits with this stratification seed.")
    args = parser.parse_args()
    execute(args.data, args.original, args.output, args.split_seed)
