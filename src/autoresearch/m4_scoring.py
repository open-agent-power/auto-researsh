"""Shared entry to the official Nixtla M4 evaluator and published checks."""

UPSTREAM = {
    "page": "https://nixtlaverse.nixtla.io/datasetsforecast/m4.html",
    "group": "Hourly",
    "seasonality": 24,
    "horizon": 48,
    "n_ts": 414,
    "forecast_url":
        "https://github.com/Nixtla/m4-forecasts/raw/master/forecasts/submission-118.zip",
    "expected": {"SMAPE": 9.328, "MASE": 0.893, "OWA": 0.440},
    "atol": 1e-3,
}

# Two published arms, not one. A single arm matching could be luck in the data
# or a scoring pipeline that happens to agree with one file; two independent
# submissions matching the same page to the same tolerance is much harder to
# get right by accident. The second arm costs one extra download.
ARMS = {
    "esrnn118": {"forecast_url": UPSTREAM["forecast_url"],
                 "label": "ESRNN submission-118",
                 "expected": {"SMAPE": 9.328, "MASE": 0.893, "OWA": 0.440}},
    "fforma245": {"forecast_url":
                  "https://github.com/Nixtla/m4-forecasts/raw/master/forecasts/submission-245.zip",
                  "label": "FFForma submission-245",
                  "expected": {"SMAPE": 11.506, "MASE": 0.819, "OWA": 0.484}},
}



def score(data_dir, forecast, group=UPSTREAM["group"]):
    from datasetsforecast.m4 import M4Evaluation

    return M4Evaluation.evaluate(str(data_dir), group, forecast)


def compare(result, expected=None):
    """Keep the two tolerances apart instead of inventing one blend."""
    import numpy as np
    expected = expected or UPSTREAM["expected"]
    rows, held = [], True
    for metric, wanted in expected.items():
        got = float(result[metric].item())
        atol_ok = bool(np.isclose(got, wanted, atol=UPSTREAM["atol"]))
        strict_ok = bool(np.isclose(got, wanted, atol=UPSTREAM["atol"],
                                    rtol=0.0))
        held = held and atol_ok
        rows.append({"metric": metric, "upstream": wanted,
                     "recomputed": round(got, 6),
                     "delta": round(got - wanted, 6),
                     "abs_delta": round(abs(got - wanted), 6),
                     "within_atol_only": strict_ok,
                     "within_atol_and_default_rtol": atol_ok})
    return rows, held
