"""Independently score three archived Fairlearn prediction arms on one frozen HMDA holdout."""

import base64
from collections import Counter
from copy import deepcopy
import csv
from hashlib import sha256
from io import StringIO
from math import isclose
from pathlib import Path

from .contracts import ResearchError, fingerprint
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


TOOL_ID = "data.fairlearn-hmda-saved-score"
ADAPTER_VERSION = "1"
EVALUATION_REF = "fairlearn-hmda-saved-holdout-v1"
SOURCE_SCHEMA = "fairlearn-hmda-saved-source-v1"
ARMS = ("unmitigated", "exponentiated_gradient", "threshold_optimizer")
GROUPS = {"1": "male", "2": "female"}
DATA_FILE = "hmda-delaware-2019.csv"
DESIGN_FILE = "design.json"
VALIDATION_FILE = "validation.json"
PREDICTIONS_FILE = "test-predictions.csv"
METRICS_FILE = "metrics.json"
VALIDATION_SHA = "d99232ab5be8bc04659a771062801ed39c21e770f049ecf35f6f2fc717576450"
STUDY_GIT = "4d0968a63c415fc37ab5163a7f5f4f241326b3d6"
STUDY_URL = (
    f"https://github.com/open-agent-power/auto-research-agentarts/blob/{STUDY_GIT}/"
    "docs/project/workbuddy/p3-fairlearn-cross-dataset-20261123.md"
)
UPSTREAM_COMMIT = "2fa7fec1eb2bb3b1adb34d8e41061a1940539533"
ROW_IDS_SHA = "d772215fb5f30ed21fe44562ef1d08961491d35cd79430842dcb9e9ce48e1a4c"
SCOPE = {
    "domain": "data",
    "contract": EVALUATION_REF,
    "dataset": "2019 Delaware HMDA disclosure, action codes 1, 2, 3",
    "population": "one archived test split of applicants with applicant_sex 1 or 2",
    "group_codes": GROUPS,
    "target": "action code 3 denial versus codes 1 originated and 2 approved but not accepted",
    "data_rows": 41834,
    "eligible_rows": 38515,
    "test_rows": 13481,
    "test_group_counts": {"female": 5031, "male": 8450},
    "ordered_test_ids_sha256": ROW_IDS_SHA,
    "split_seed": 20261123,
    "archived_fit_seed": 1234,
    "archived_study_git": STUDY_GIT,
    "archived_fairlearn_commit": UPSTREAM_COMMIT,
    "archived_fairlearn_license": "MIT",
}
DATA_ORIGIN = {
    "bytes": 16470731,
    "sha256": "ec8d26fd94bc38a9e5c2a5f0db47c9488054c66586159f61121e4aab222fb259",
    "url": "https://ffiec.cfpb.gov/v2/data-browser-api/view/csv?states=DE&years=2019&actions_taken=1%2C2%2C3",
}
ARCHIVE = {
    DESIGN_FILE: {"bytes": 506389, "sha256": "2c07dd67e69682621b2d91cbf1d1c60d41a0392d1ae90b2b343ac7b6edfe7cce"},
    VALIDATION_FILE: {"bytes": 4520, "sha256": VALIDATION_SHA},
    PREDICTIONS_FILE: {"bytes": 262690, "sha256": "7c2aacfa884d3e7ef2a9bae07512c21c585d05ee2646e2e27c4672be04092c9d"},
    METRICS_FILE: {"bytes": 3192, "sha256": "0a673e39341459ba90417e42860de22c80038da85b73f9a86d3f239be09e668b"},
}
ORIGINS = {DATA_FILE: DATA_ORIGIN, **ARCHIVE}
COLUMNS = ("source_row", "label", "group", "unmitigated", "threshold_optimizer", "exponentiated_gradient")
FPR = "false_positive_rate"
FNR = "false_negative_rate"
BA = "balanced_accuracy"
EO = "equalized_odds_difference"
POPULATION = "2019 Delaware HMDA frozen held-out rows"
FOLLOWUP = "查同一 HMDA 划分的原 validation.json 第 2–19 行及末尾 selected_inner，核对验证集选臂和阈值。"
REMAINING = "补同一 Delaware HMDA 口径的独立年份留出切分及女性组分母和漏判率区间。"


def _require(condition, code, message):
    if not condition:
        raise ResearchError(code, message)


def _digest(raw):
    return sha256(raw).hexdigest()


def code_identity():
    return _digest(Path(__file__).read_bytes())


def _verify_bytes(raw, identity, file_name):
    _require(len(raw) == identity["bytes"] and _digest(raw) == identity["sha256"],
             "EVIDENCE_CHANGED", f"{file_name} differs from the pinned Delaware HMDA study.")


def _read_pinned(path, identity):
    try:
        raw = _read_file(Path(path).absolute(), identity["bytes"])
    except OSError:
        raise ResearchError("INVALID_SOURCE", f"Missing original archive file {Path(path).name}.") from None
    _verify_bytes(raw, identity, Path(path).name)
    return raw


def _checked_archive(packet):
    required = {"schema_version", "scope", "origins", "archive_base64", "snapshot_sha256"}
    _require(type(packet) is dict and set(packet) == required and packet["schema_version"] == SOURCE_SCHEMA
             and packet["scope"] == SCOPE and packet["origins"] == ORIGINS,
             "INVALID_SOURCE", "Expected the single frozen Delaware HMDA cohort and archived source identities.")
    encoded = packet["archive_base64"]
    _require(type(encoded) is dict and set(encoded) == set(ARCHIVE),
             "INVALID_SOURCE", "The four pinned HMDA archive members are required.")
    decoded = {}
    for name, identity in ARCHIVE.items():
        value = encoded[name]
        _require(type(value) is str and len(value) == 4 * ((identity["bytes"] + 2) // 3),
                 "INVALID_SOURCE", f"{name} has the wrong encoded size.")
        try:
            raw = base64.b64decode(value, validate=True)
        except ValueError:
            raise ResearchError("INVALID_SOURCE", f"Invalid base64 in {name}.") from None
        _verify_bytes(raw, identity, name)
        decoded[name] = raw
    body = {key: value for key, value in packet.items() if key != "snapshot_sha256"}
    _require(packet["snapshot_sha256"] == fingerprint(body), "EVIDENCE_CHANGED", "The sealed HMDA packet changed.")
    return decoded


def load_source(raw):
    packet = parse_json(raw, maximum=1_045_000, code="INVALID_SOURCE")
    _checked_archive(packet)
    return packet


def _rows(design, raw):
    test_ids = design["test_ids"]
    test_set = set(test_ids)
    training, validation, fit = (set(design[key]) for key in ("training_ids", "validation_ids", "fit_ids"))
    _require(design["source_sha256"] == DATA_ORIGIN["sha256"] and design["split_seed"] == SCOPE["split_seed"]
             and fingerprint(test_ids) == ROW_IDS_SHA and len(test_set) == SCOPE["test_rows"]
             and not (training & validation or training & test_set or validation & test_set)
             and fit <= training and len(training | validation | test_set) == SCOPE["eligible_rows"],
             "HMDA_SCORE_MISMATCH", "The archived training, fit, validation or test membership changed.")
    reader = csv.DictReader(StringIO(raw.decode("utf-8"), newline=""))
    _require(reader.fieldnames == list(COLUMNS), "HMDA_SCORE_MISMATCH", "Prediction columns changed.")
    records = []
    for row in reader:
        _require(row["group"] in GROUPS.values() and all(row[key] in {"0", "1"} for key in ("label", *ARMS)),
                 "HMDA_SCORE_MISMATCH", "Expected binary labels, predictions and the two frozen groups.")
        records.append((int(row["source_row"]), int(row["label"]), row["group"], [int(row[arm]) for arm in ARMS]))
    _require([row[0] for row in records] == test_ids
             and dict(Counter(row[2] for row in records)) == SCOPE["test_group_counts"],
             "HMDA_SCORE_MISMATCH", "The ordered test membership or group counts changed.")
    return records


def capture_source(directory, disclosure):
    """Locally verify every saved test label and group against the pinned CFPB bytes, then seal."""
    root = Path(directory)
    original = _read_pinned(disclosure, DATA_ORIGIN)
    raw = {name: _read_pinned(root / name, identity) for name, identity in ARCHIVE.items()}
    design = parse_json(raw[DESIGN_FILE], maximum=ARCHIVE[DESIGN_FILE]["bytes"], code="INVALID_SOURCE")
    records = _rows(design, raw[PREDICTIONS_FILE])
    projected = {index: (label, group) for index, label, group, _ in records}
    reader = csv.DictReader(StringIO(original.decode("utf-8"), newline=""))
    verified = 0
    for index, row in enumerate(reader):
        if index in projected:
            expected = (int(row["action_taken"] == "3"), GROUPS.get(row["applicant_sex"]))
            _require(expected == projected[index] and row["state_code"] == "DE" and row["activity_year"] == "2019"
                     and row["action_taken"] in {"1", "2", "3"},
                     "HMDA_SCORE_MISMATCH", "A saved test label or group differs from the original disclosure.")
            verified += 1
    _require(verified == SCOPE["test_rows"], "HMDA_SCORE_MISMATCH", "Disclosure row coverage changed.")
    body = {"schema_version": SOURCE_SCHEMA, "scope": deepcopy(SCOPE), "origins": deepcopy(ORIGINS),
            "archive_base64": {name: base64.b64encode(asset).decode("ascii") for name, asset in raw.items()}}
    return {**body, "snapshot_sha256": fingerprint(body)}


def _rates(counts):
    tn, fp, fn, tp = (counts[label, prediction] for label, prediction in ((0, 0), (0, 1), (1, 0), (1, 1)))
    _require(tn + fp > 0 and fn + tp > 0, "HMDA_SCORE_MISMATCH", "A group lacks one outcome class.")
    fpr, fnr = fp / (tn + fp), fn / (tp + fn)
    return {"counts": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
            "rows": tn + fp + fn + tp, FPR: fpr, FNR: fnr, BA: ((1 - fpr) + (1 - fnr)) / 2}


def _score(records):
    count = {arm: {group: Counter() for group in GROUPS.values()} for arm in ARMS}
    for _, label, group, predictions in records:
        for arm, prediction in zip(ARMS, predictions):
            count[arm][group][label, prediction] += 1
    scores = {}
    for arm, by_group in count.items():
        groups = {group: _rates(group_counts) for group, group_counts in by_group.items()}
        gaps = {key: abs(groups["female"][key] - groups["male"][key]) for key in (FPR, FNR, BA)}
        scores[arm] = {"by_group": groups, "difference": gaps, EO: max(gaps[FPR], gaps[FNR]),
                       "overall": _rates(by_group["female"] + by_group["male"])}
    return scores


def _verify_archive_scores(scores, receipt):
    def compare(expected, observed):
        if isinstance(expected, dict):
            return all(compare(value, observed[key]) for key, value in expected.items())
        return isclose(expected, observed, rel_tol=0, abs_tol=1e-12)

    _require(receipt["data_sha256"] == DATA_ORIGIN["sha256"] and receipt["commit"] == UPSTREAM_COMMIT
             and receipt["predictions_sha256"] == ARCHIVE[PREDICTIONS_FILE]["sha256"]
             and receipt["test_rows"] == SCOPE["test_rows"] and receipt["group_counts"] == SCOPE["test_group_counts"]
             and set(receipt["metrics"]) == set(ARMS) and compare(receipt["metrics"], scores),
             "HMDA_SCORE_MISMATCH", "Native confusion-based scores differ from the archived holdout receipt.")


def _contrast(scores, chosen, tolerance):
    baseline = scores["unmitigated"]
    selected = scores[chosen]
    odds_delta = selected[EO] - baseline[EO]
    accuracy_delta = selected["overall"][BA] - baseline["overall"][BA]
    return {"equalized_odds_delta": odds_delta, "balanced_accuracy_delta": accuracy_delta,
            "gap_deltas": {key: selected["difference"][key] - baseline["difference"][key] for key in (FPR, FNR)},
            "group_rate_deltas": {group: {key: selected["by_group"][group][key] - baseline["by_group"][group][key]
                                         for key in (FPR, FNR)}
                                  for group in GROUPS.values()},
            "overall_rate_deltas": {key: selected["overall"][key] - baseline["overall"][key] for key in (FPR, FNR)},
            "balanced_accuracy_tolerance": tolerance,
            "lower_gap_within_tolerance": odds_delta < 0 and accuracy_delta >= -tolerance}


def execute(packet, dimension=None):
    _require(dimension is None, "INVALID_REQUEST", "The sealed HMDA holdout has no dimension overrides.")
    raw = _checked_archive(packet)
    design, validation, receipt = (parse_json(raw[key], maximum=ARCHIVE[key]["bytes"], code="INVALID_SOURCE")
                                   for key in (DESIGN_FILE, VALIDATION_FILE, METRICS_FILE))
    scores = _score(_rows(design, raw[PREDICTIONS_FILE]))
    _verify_archive_scores(scores, receipt)
    chosen = validation["selected_arm"]
    _require(chosen == receipt["selected_arm"] and chosen in ARMS, "HMDA_SCORE_MISMATCH",
             "The preserved validation and holdout receipts disagree on the selected arm.")
    comparison = _contrast(scores, chosen, design["validation_balanced_accuracy_tolerance"])
    archived_selection = {"arm": chosen, "validation_sha256": VALIDATION_SHA,
                          "inner": validation["selected_inner"], "eligible_candidates": validation["eligible_inner_count"],
                          "validation_rows": len(design["validation_ids"])}
    summary = {"test_rows": SCOPE["test_rows"], "group_counts": deepcopy(SCOPE["test_group_counts"]),
               "confusion_cells": len(ARMS) * len(GROUPS) * 4,
               "native_scores": scores, "archived_selection": archived_selection,
               "validation_selected_contrast": comparison}
    evidence = {"source_snapshot_sha256": packet["snapshot_sha256"], "origins": deepcopy(ORIGINS),
                "ordered_test_ids_sha256": ROW_IDS_SHA}
    metrics = [{"name": f"{arm}.{name}", "value": value, "unit": "ratio", "rows": SCOPE["test_rows"],
                "population": POPULATION}
               for arm, score in scores.items()
               for name, value in ((EO, score[EO]), (BA, score["overall"][BA]),
                                   ("false_positive_rate_gap", score["difference"][FPR]),
                                   ("false_negative_rate_gap", score["difference"][FNR]))]
    return {"tool_id": TOOL_ID, "adapter_version": ADAPTER_VERSION, "status": "completed",
            "observations": [{"producer": TOOL_ID, "kind": "fairlearn_hmda_saved_score",
                              "outcome": "archived_holdout_scores_verified", "values": summary, "evidence_refs": [evidence]}],
            "metrics": metrics, "evidence_refs": [evidence],
            "result": {"schema_version": "fairlearn-hmda-saved-result-v1", "scope": deepcopy(SCOPE), "summary": summary},
            "failure": None, "new_fits": 0, "scientific_validation": False}


def next_decision(tool_result):
    summary = tool_result["result"]["summary"]
    contrast = summary["validation_selected_contrast"]
    female_fnr = contrast["group_rate_deltas"]["female"][FNR]
    return {"project_status": "waiting", "next_action": {"method_id": "research.source-selection", "kind": "evidence_task",
            "required_evidence": [FOLLOWUP, REMAINING], "execution_status": "not_executed"},
            "reason": f"留出复算的两组最大误差差距变化 {contrast['equalized_odds_delta']:+.6f}，"
                      f"女性组漏判率变化 {female_fnr:+.6f}。核对该 HMDA 方案为何在验证集选定。",
            "scientific_validation": False}
