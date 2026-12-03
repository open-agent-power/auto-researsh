"""Compute paired conditional bootstrap intervals on the one archived HMDA holdout."""

import argparse
import base64
from collections import Counter
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import platform
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from autoresearch import fairlearn_hmda_adapter as hmda
from autoresearch.contracts import ResearchError, canonical, fingerprint

DESIGN = ROOT / "docs/project/workbuddy/p3-fairlearn-hmda-interval-design-20261123.json"
DESIGN_SHA = "7dfd624669280ce4ebfc69deb95227dcb592b5764b19d04eccbe09119ed62fa7"
UCI_PREDICTIONS_SHA = "ead1e0db208435a171c6651565187fdccb38c2b2bf52cdd6e538297e7edf55f4"


def read_exact(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"The bytes of {path.name} differ from the frozen input.")
    return raw


def paired_counts(predictions, strata, reference, candidate):
    index = {tuple(stratum): i for i, stratum in enumerate(strata)}
    counts = np.zeros((len(strata), 4), dtype=np.int64)
    reader = csv.DictReader(StringIO(predictions.decode("utf-8"), newline=""))
    for record in reader:
        group_label = (record["group"], int(record["label"]))
        category = 2 * int(record[reference]) + int(record[candidate])
        counts[index[group_label], category] += 1
    return counts


def female_discordance(predictions, reference, candidate):
    count = Counter()
    reader = csv.DictReader(StringIO(predictions.decode("utf-8"), newline=""))
    for record in reader:
        if record["group"] == "female" and record["label"] == "1":
            missed_in_reference = record[reference] == "0"
            missed_in_candidate = record[candidate] == "0"
            count[missed_in_reference, missed_in_candidate] += 1
    result = {
        "actual_positives": sum(count.values()),
        "both_correct": count[False, False],
        "both_missed": count[True, True],
        "reference_correct_candidate_missed": count[False, True],
        "reference_missed_candidate_correct": count[True, False],
        "reference_missed": count[True, True] + count[True, False],
        "candidate_missed": count[True, True] + count[False, True],
    }
    result["paired_fnr_delta"] = (
        result["reference_correct_candidate_missed"] - result["reference_missed_candidate_correct"]
    ) / result["actual_positives"]
    return result


def endpoints(draws, positive_indices):
    positives = draws[..., positive_indices[0]] + draws[..., positive_indices[1]]
    totals = draws.sum(axis=-1)
    fp_female, tp_female, fp_male, tp_male = positives
    n_female, p_female, n_male, p_male = totals
    fnr_female = 1 - tp_female / p_female
    fnr_male = 1 - tp_male / p_male
    fpr_gap = np.abs(fp_female / n_female - fp_male / n_male)
    fnr_gap = np.abs(fnr_female - fnr_male)
    pooled_tpr = (tp_female + tp_male) / (p_female + p_male)
    pooled_tnr = 1 - (fp_female + fp_male) / (n_female + n_male)
    return {"female_fnr": fnr_female, "equalized_odds_gap": np.maximum(fpr_gap, fnr_gap),
            "balanced_accuracy": (pooled_tpr + pooled_tnr) / 2}


def scope_guard(packet, uci_predictions):
    changed = dict(packet, archive_base64=dict(packet["archive_base64"]))
    fixed_size = hmda.ARCHIVE[hmda.PREDICTIONS_FILE]["bytes"]
    wrong = uci_predictions[:fixed_size].ljust(fixed_size, b" ")
    changed["archive_base64"][hmda.PREDICTIONS_FILE] = base64.b64encode(wrong).decode("ascii")
    del changed["snapshot_sha256"]
    changed["snapshot_sha256"] = fingerprint(changed)
    try:
        hmda.load_source(canonical(changed).encode("utf-8"))
    except ResearchError as error:
        if error.code == "EVIDENCE_CHANGED":
            return {"prior_prediction_sha256": UCI_PREDICTIONS_SHA, "sealed_substitution_rejected": error.code}
        raise
    raise RuntimeError("The HMDA boundary accepted the historical UCI frozen predictions.")


def verify_point_counts(reference_scores, candidate_scores, summaries, discordance, counts):
    n_female_positive = counts[1].tolist()
    paired = [discordance[key] for key in (
        "both_missed", "reference_missed_candidate_correct", "reference_correct_candidate_missed", "both_correct")]
    if n_female_positive != paired:
        raise RuntimeError("Independent female discordance recount disagrees with the bootstrap population.")
    expected = {"female_fnr": lambda score: score["by_group"]["female"][hmda.FNR],
                "equalized_odds_gap": lambda score: score[hmda.EO],
                "balanced_accuracy": lambda score: score["overall"][hmda.BA]}
    for endpoint, getter in expected.items():
        point = summaries[endpoint]
        if not np.allclose([point["reference"], point["candidate"], point["delta"]],
                           [getter(reference_scores), getter(candidate_scores),
                            getter(candidate_scores) - getter(reference_scores)], atol=1e-12, rtol=0):
            raise RuntimeError(f"{endpoint} differs from the native score receipt.")
    if abs(summaries["female_fnr"]["delta"] - discordance["paired_fnr_delta"]) > 1e-12:
        raise RuntimeError("Female FNR delta differs from the directional discordance.")


def run(packet_path, uci_path, output):
    design = json.loads(read_exact(DESIGN, DESIGN_SHA))
    config = design["bootstrap"]
    runtime = {"numpy_version": np.__version__, "python": platform.python_version(),
               "system": platform.system(), "machine": platform.machine()}
    if runtime != {key: config[key] for key in runtime}:
        raise ValueError("Use the frozen NumPy, Python and platform versions.")
    packet = hmda.load_source(read_exact(packet_path, design["source_packet_sha256"]))
    if packet["snapshot_sha256"] != design["source_snapshot_sha256"]:
        raise ValueError("The native source snapshot differs from the frozen interval design.")
    native = hmda.execute(packet)["result"]["summary"]
    reference, candidate = (design["comparison"][key] for key in ("reference", "candidate"))
    archive = native["archived_selection"]
    if (archive["arm"], archive["inner"]["epsilon"], archive["inner"]["index"]) != (candidate, 0.02, 10):
        raise ValueError("The validation-selected archived intervention differs.")
    guard = scope_guard(packet, read_exact(uci_path, UCI_PREDICTIONS_SHA))
    predictions = base64.b64decode(packet["archive_base64"][hmda.PREDICTIONS_FILE], validate=True)
    counts = paired_counts(predictions, config["strata_order"], reference, candidate)
    discordance = female_discordance(predictions, reference, candidate)
    rng = np.random.Generator(np.random.PCG64(config["seed"]))
    draws = np.stack([rng.multinomial(int(cells.sum()), cells / cells.sum(), size=config["draws"])
                      for cells in counts])
    point_ref, point_candidate = endpoints(counts, (2, 3)), endpoints(counts, (1, 3))
    boot_ref, boot_candidate = endpoints(draws, (2, 3)), endpoints(draws, (1, 3))

    def interval(values):
        return np.quantile(values, config["probabilities"], method=config["quantile_method"]).tolist()

    summaries = {}
    for key, endpoint in design["endpoints"].items():
        summaries[key] = {"role": endpoint["role"], "reference": float(point_ref[key]),
                          "candidate": float(point_candidate[key]), "delta": float(point_candidate[key] - point_ref[key]),
                          "delta_interval": interval(boot_candidate[key] - boot_ref[key])}
    verify_point_counts(native["native_scores"][reference], native["native_scores"][candidate],
                        summaries, discordance, counts)
    output.mkdir(parents=True)
    draw_path = output / "paired-multinomial-draws.npy"
    with draw_path.open("xb") as stream:
        np.save(stream, draws.astype("<u2"), allow_pickle=False)
    raw_draws = draw_path.read_bytes()
    result = {
        "design_sha256": DESIGN_SHA, "runtime": runtime, "scope": packet["scope"],
        "source_packet_sha256": design["source_packet_sha256"],
        "source_snapshot_sha256": design["source_snapshot_sha256"],
        "predictions_sha256": design["predictions_sha256"], "scope_guard": guard,
        "comparison": design["comparison"], "intervals": summaries,
        "female_fnr_individual_intervals": {"reference": interval(boot_ref["female_fnr"]),
                                            "candidate": interval(boot_candidate["female_fnr"])},
        "female_actual_positive_pair_audit": discordance,
        "strata_order": config["strata_order"], "prediction_pair_order": config["prediction_pair_order"],
        "strata_pair_counts": counts.tolist(),
        "draw_record": {"file": draw_path.name, "bytes": len(raw_draws), "sha256": sha256(raw_draws).hexdigest(),
                        "shape": list(draws.shape), "dtype": "<u2"},
        "new_model_fits": 0, "paid_requests": 0, "limitations": design["reporting"]["limitations"],
    }
    (output / "intervals.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"intervals": summaries, "female_actual_positive_pair_audit": discordance}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--uci-predictions", type=Path, required=True, help="Archived UCI date-seed negative control.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.packet, args.uci_predictions, args.output)


if __name__ == "__main__":
    main()
