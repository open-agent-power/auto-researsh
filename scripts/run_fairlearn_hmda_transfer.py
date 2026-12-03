"""Run the fixed Fairlearn holdout protocol on the public Delaware HMDA extract."""

import argparse
from hashlib import sha256
from importlib.metadata import distribution, version
import json
import os
from pathlib import Path

from run_fairlearn_credit_example import COMMIT, DATA_SHA as CREDIT_SHA
from run_fairlearn_credit_holdout import EPSILONS, SEED, TOLERANCE, evaluate_holdout, save


SOURCE_URL = "https://ffiec.cfpb.gov/v2/data-browser-api/view/csv?states=DE&years=2019&actions_taken=1%2C2%2C3"
SOURCE_SHA = "ec8d26fd94bc38a9e5c2a5f0db47c9488054c66586159f61121e4aab222fb259"
SPLIT_SEED = 20261123
CATEGORICAL = ["loan_type", "loan_purpose", "occupancy_type", "lien_status", "construction_method", "total_units"]
FEATURES = ["income", *CATEGORICAL]
VERSIONS = {"fairlearn": "0.16.0.dev0", "lightgbm": "4.6.0", "numpy": "2.2.6", "scipy": "1.16.3",
            "scikit-learn": "1.8.0", "pandas": "2.3.3"}


def execute(data, output):
    if sha256(data.read_bytes()).hexdigest() != SOURCE_SHA:
        raise ValueError("The HMDA file differs from the frozen Delaware extract.")
    versions = {name: version(name) for name in VERSIONS}
    fairlearn_origin = json.loads(distribution("fairlearn").read_text("direct_url.json") or "{}")
    if versions != VERSIONS or fairlearn_origin.get("vcs_info", {}).get("commit_id") != COMMIT:
        raise ValueError("Install the frozen Fairlearn commit and package versions before fitting.")
    os.environ.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
    import pandas as pd
    from sklearn.model_selection import train_test_split

    frame = pd.read_csv(data, usecols=[*FEATURES, "state_code", "activity_year", "action_taken", "applicant_sex"],
                        dtype={name: str for name in CATEGORICAL})
    if (len(frame) != 41834 or set(frame["state_code"]) != {"DE"} or set(frame["activity_year"]) != {2019}
            or set(frame["action_taken"]) != {1, 2, 3}):
        raise ValueError("The registered state, activity year or action codes differ from the protocol.")
    included = frame["applicant_sex"].isin([1, 2])
    eligible = frame.loc[included]
    if len(eligible) != 38515:
        raise ValueError("The frozen applicant sex filter changed.")
    features = eligible[FEATURES]
    labels = eligible["action_taken"].eq(3).astype(int)
    groups = eligible["applicant_sex"].map({1: "male", 2: "female"})
    strata = groups + "-" + labels.astype(str)
    development, test = train_test_split(eligible.index.tolist(), test_size=0.35, random_state=SPLIT_SEED,
                                         stratify=strata)
    train, validation = train_test_split(development, test_size=0.2, random_state=SPLIT_SEED,
                                         stratify=strata.loc[development])
    if len(set(train) | set(validation) | set(test)) != len(eligible):
        raise ValueError("The training, validation or test row sets overlap.")
    positives = labels.loc[train].loc[lambda part: part.eq(1)].index
    negatives = labels.loc[train].loc[lambda part: part.eq(0)]
    sample = positives.union(negatives.sample(n=len(positives), random_state=SEED).index)

    output.mkdir(parents=True)
    save(output / "design.json", {"source_url": SOURCE_URL, "source_sha256": SOURCE_SHA, "upstream_commit": COMMIT,
                                  "prior_credit_data_sha256": CREDIT_SHA, "source_rows": len(frame),
                                  "eligible_rows": len(eligible), "excluded_by_applicant_sex":
                                  frame.loc[~included, "applicant_sex"].value_counts().to_dict(),
                                  "missing_income_rows": int(features["income"].isna().sum()),
                                  "group_field": "applicant_sex", "positive_action_code": 3,
                                  "negative_action_codes": [1, 2], "predictors": FEATURES, "seed": SEED,
                                  "split_seed": SPLIT_SEED, "split_strata": ["applicant_sex", "label"],
                                  "training_ids": train, "fit_ids": sample.tolist(), "validation_ids": validation,
                                  "test_ids": test, "epsilons": list(EPSILONS),
                                  "validation_balanced_accuracy_tolerance": TOLERANCE})
    evaluate_holdout(features, labels, groups, sample, validation, test, CATEGORICAL, output,
                     {"commit": COMMIT, "data_sha256": SOURCE_SHA, "versions": versions})
    receipt = json.loads((output / "metrics.json").read_bytes())
    baseline = receipt["metrics"]["unmitigated"]
    selected = receipt["metrics"][receipt["selected_arm"]]
    odds_delta = selected["equalized_odds_difference"] - baseline["equalized_odds_difference"]
    accuracy_delta = selected["overall"]["balanced_accuracy"] - baseline["overall"]["balanced_accuracy"]
    save(output / "transfer.json", {"prior_data_sha256": CREDIT_SHA, "data_sha256": SOURCE_SHA,
                                    "selected_arm": receipt["selected_arm"],
                                    "equalized_odds_difference_delta": odds_delta,
                                    "balanced_accuracy_delta": accuracy_delta,
                                    "false_positive_rate_difference_delta": selected["difference"]["false_positive_rate"]
                                    - baseline["difference"]["false_positive_rate"],
                                    "false_negative_rate_difference_delta": selected["difference"]["false_negative_rate"]
                                    - baseline["difference"]["false_negative_rate"],
                                    "same_direction_within_tolerance": odds_delta < 0 and accuracy_delta >= -TOLERANCE})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    execute(args.data, args.output)
