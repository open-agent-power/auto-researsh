"""Refit the regressions printed in the archived social-network manuscript."""

import argparse
from decimal import Decimal
from importlib.metadata import version
from io import BytesIO
from math import exp
from pathlib import Path

from inspect_data_to_paper_archive import BLOBS, member_assets, source_bytes
from workbench_evidence_requests import save


PUBLISHED = {
    "logit": {"page": 3, "estimate": ["-1.53", "-0.00446", "-0.00848"],
              "standard_error": ["0.057", "0.0016", "0.00163"], "z": ["-26.8", "-2.79", "-5.19"]},
    "poisson": {"page": 4, "estimate": ["1.58", "1.59", "0.000146"],
                "standard_error": ["0.0284", "0.0266", "6.3e-5"], "z": ["55.5", "59.7", "2.32"]},
}
LOGIT_FORMULA = "same_state~State_codes_from+State_codes_to"
POISSON_FORMULA = "interaction_count~same_chamber+nodeFrom"


def as_published(fit, kind, formula):
    terms = list(fit.params.index)
    metrics = {name: values.tolist() for name, values in (
        ("estimate", fit.params), ("standard_error", fit.bse), ("z", fit.tvalues), ("p", fit.pvalues))}
    published = PUBLISHED[kind]
    matched = {name: [Decimal(str(actual)).quantize(Decimal(ref)) == Decimal(ref)
                      for actual, ref in zip(metrics[name], published[name], strict=True)]
               for name in ("estimate", "standard_error", "z")}
    return {"formula": formula, "terms": terms, "rows": int(fit.nobs), "converged": bool(fit.mle_retvals["converged"]),
            "values": metrics, "published": published, "matches_display_precision": matched,
            "all_displayed_fields_match": all(all(check) for check in matched.values())}


def regressions(archive, inputs):
    import pandas as pd
    from statsmodels.formula.api import logit, poisson

    source_bytes(archive, "manuscriptB-v0.pdf")
    raw, edge_bytes = member_assets(archive, inputs)
    edges = pd.read_csv(BytesIO(edge_bytes), sep=r"\s+", header=None, names=["nodeFrom", "nodeTo"], dtype=int)
    variants = {}
    for name, data in raw.items():
        members = pd.read_csv(BytesIO(data))
        members["State_codes"] = members["State"].astype("category").cat.codes
        joined = edges.merge(members, left_on="nodeFrom", right_index=True, how="left", validate="many_to_one")
        joined = joined.merge(members, left_on="nodeTo", right_index=True, how="left", suffixes=("_from", "_to"), validate="many_to_one")
        if len(joined) != len(edges) or joined[["State_from", "State_to", "Chamber_from", "Chamber_to"]].isna().any().any():
            raise ValueError(f"The {name} input did not map all directed edges.")
        joined["same_state"] = joined["State_from"].eq(joined["State_to"]).astype(int)
        joined["same_chamber"] = joined["Chamber_from"].eq(joined["Chamber_to"]).astype(int)
        grouped = joined.groupby(["nodeFrom", "same_chamber"]).size().reset_index(name="interaction_count")
        logistic = logit(LOGIT_FORMULA, data=joined).fit(disp=False)
        count = poisson(POISSON_FORMULA, data=grouped).fit(disp=False)
        variants[name] = {"member_rows": len(members), "edges": len(joined),
                          "logit": as_published(logistic, "logit", LOGIT_FORMULA),
                          "poisson": as_published(count, "poisson", POISSON_FORMULA),
                          "same_chamber_exp_coefficient": exp(float(count.params["same_chamber"]))}
    if not all(fit[kind]["converged"] for fit in variants.values() for kind in ("logit", "poisson")):
        raise RuntimeError("An original formula failed to converge; inspect the supplied input snapshots.")
    return {"manuscript_blob": BLOBS["manuscriptB-v0.pdf"], "published_analysis_code_pages": [13, 14],
            "versions": {name: version(name) for name in ("numpy", "pandas", "scipy", "statsmodels", "patsy")},
            "identical_edge_bytes": True, "member_versions": variants,
            "scope": "Original printed formulas and rounding check. Historical input identity and inference validity remain unresolved."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "inputs", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    result = save(args.output, regressions(args.archive, args.inputs))
    for name, fit in result["member_versions"].items():
        print(name, fit["logit"]["all_displayed_fields_match"], fit["poisson"]["all_displayed_fields_match"],
              fit["same_chamber_exp_coefficient"])
