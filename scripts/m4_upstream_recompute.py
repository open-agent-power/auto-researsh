"""Recompute the Nixtla M4 Hourly example with the upstream evaluator.

Keep the scoring outcome separate from input and execution failures:

    0  every upstream assertion held (within the published tolerance)
    1  the evaluator ran and at least one number disagreed
    2  a declared precondition is missing
    3  the evaluator failed before producing scores

A single "non-zero" would let a blocked run read as a failed reproduction, or
worse, let a skipped run read as a pass. The upstream page asserts

    SMAPE 9.328   MASE 0.893   OWA 0.440     np.isclose(atol=1e-3)

with the default rtol=1e-5 still in force -- np.isclose is atol + rtol*|b|, so
quoting only atol would overstate the tolerance for the two larger numbers.
Both are reported here rather than summarised.

The offline input layout was verified against datasetsforecast 1.1.0.
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.m4_scoring import ARMS, UPSTREAM, compare, score


def probe():
    """Report what is installed without importing anything heavy twice."""
    rows = {}
    for name in ("numpy", "pandas", "scipy", "datasetsforecast"):
        try:
            module = __import__(name)
            rows[name] = {"state": "present",
                          "version": getattr(module, "__version__", None)}
        except Exception as exc:                    # noqa: BLE001 - reported
            rows[name] = {"state": "absent",
                          "error": "%s: %s" % (type(exc).__name__, exc)}
    return rows


def evaluate(data_dir, forecast_url, group=UPSTREAM["group"]):
    started = time.time()
    result = score(data_dir, forecast_url, group)
    return result, round(time.time() - started, 1)


class LocalInputsUnavailable(Exception):
    """The local-only scorer's inputs or expected layout are unavailable."""


def evaluate_local_inputs(data_dir, arm):
    """Run the pinned scorer against staged local files and an empty derived cache."""
    from datasetsforecast import __version__

    if __version__ != "1.1.0":
        raise LocalInputsUnavailable("Offline scoring requires datasetsforecast 1.1.0 with the verified local input layout.")
    forecast_url = ARMS[arm]["forecast_url"]
    files = [f"m4/datasets/{name}" for name in (
        "Hourly-train.csv", "Hourly-test.csv", "M4-info.csv",
        "submission-Naive2.zip", "submission-Naive2.csv",
    )]
    files.append(f"m4/benchmarks/{forecast_url.rsplit('/', 1)[-1]}")
    missing = [name for name in files if not (data_dir / name).is_file()]
    if missing:
        raise LocalInputsUnavailable("Missing local inputs: " + ", ".join(missing))

    with tempfile.TemporaryDirectory(prefix="m4-local-") as temporary:
        staged_root = Path(temporary)
        inputs = {}
        for name in files:
            staged = staged_root / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(data_dir / name, staged)
            with staged.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            inputs[name] = {"sha256": digest, "bytes": staged.stat().st_size}
        result, seconds = evaluate(staged_root, forecast_url)
    return result, seconds, inputs


def render(rows, seconds, packages, data_dir, arm_label="ESRNN submission-118"):
    """Body of the report only.

    The exit line is printed by the caller, once. An earlier version printed it
    here *and* at the call site, so the precondition path emitted both
    "EXIT 1 (UPSTREAM_ASSERTIONS_FAILED)" and "EXIT 2 (PRECONDITION_MISSING)"
    for one run -- the same ambiguous-exit-code failure this project has
    already recorded three times. Two labels on one run is worse than none.
    """
    lines = ["M4 Hourly upstream recompute -- %s" % arm_label, "",
             "packages:"]
    for name, row in packages.items():
        lines.append("  %-18s %-8s %s" % (name, row["state"],
                                           row.get("version") or row.get("error", "")))
    lines += ["", "evaluator ran in %ss, data dir %s" % (seconds, data_dir), ""]
    if not rows:
        lines.append("no metric was produced")
        return "\n".join(lines)
    lines.append("%-6s %10s %12s %10s  %s" % ("metric", "upstream", "recomputed",
                                              "delta", "verdict"))
    for row in rows:
        lines.append("%-6s %10.3f %12.6f %10.6f  %s" % (
            row["metric"], row["upstream"], row["recomputed"], row["delta"],
            "match" if row["within_atol_and_default_rtol"] else "MISMATCH"))
    lines.append("")
    lines.append("tolerance as published: atol=1e-3 with np.isclose default rtol=1e-5")
    return "\n".join(lines)


EXITS = {0: "UPSTREAM_ASSERTIONS_HELD",
         1: "UPSTREAM_ASSERTIONS_FAILED",
         2: "PRECONDITION_MISSING",
         3: "EVALUATOR_DID_NOT_RUN"}


def finish(code, rows=None, seconds=0.0, packages=None, data_dir="",
           arm_label="ESRNN submission-118"):
    print(render(rows or [], seconds, packages or {}, data_dir, arm_label))
    print("EXIT %d (%s)" % (code, EXITS[code]))
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="runs/m4-upstream-20261121/data")
    parser.add_argument("--arm", default="esrnn118", choices=sorted(ARMS))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--probe-only", action="store_true")
    parser.add_argument("--offline", action="store_true",
                        help="Stage the local M4 Hourly files and rebuild the scorer cache in a temporary directory.")
    args = parser.parse_args(argv)

    arm = ARMS[args.arm]
    packages = probe()
    if args.probe_only:
        print(json.dumps(packages, indent=2, sort_keys=True))
        missing = [n for n, r in packages.items() if r["state"] == "absent"]
        return 2 if missing else 0

    if any(r["state"] == "absent" for r in packages.values()):
        return finish(2, packages=packages, data_dir=args.data_dir,
                      arm_label=arm["label"])

    data_dir = Path(args.data_dir)
    inputs = None
    try:
        if args.offline:
            result, seconds, inputs = evaluate_local_inputs(data_dir, args.arm)
        else:
            data_dir.mkdir(parents=True, exist_ok=True)
            result, seconds = evaluate(data_dir, arm["forecast_url"])
    except LocalInputsUnavailable as exc:
        print(str(exc))
        return finish(2, packages=packages, data_dir=args.data_dir, arm_label=arm["label"])
    except Exception as exc:                        # noqa: BLE001 - reported
        print("evaluator raised %s: %s" % (type(exc).__name__, exc))
        return finish(3, packages=packages, data_dir=args.data_dir,
                      arm_label=arm["label"])

    rows, held = compare(result, arm["expected"])
    if args.json:
        receipt = {"arm": args.arm, "packages": packages, "metrics": rows,
                   "held": held, "seconds": seconds}
        if inputs is not None:
            receipt["local_inputs"] = inputs
        print(json.dumps(receipt, indent=2, sort_keys=True))
        print("EXIT %d (%s)" % (0 if held else 1, EXITS[0 if held else 1]))
    else:
        finish(0 if held else 1, rows, seconds, packages, args.data_dir,
               arm["label"])
    return 0 if held else 1


if __name__ == "__main__":
    sys.exit(main())
