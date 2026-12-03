"""Select a bounded original Citrine record from a completed native Matbench score."""

from hashlib import sha256
import gzip
import json
from math import isfinite
import re

from . import matbench_citrine as citrine, matbench_steels_adapter as matbench
from .contracts import ResearchError, fingerprint
from .research_recipe import parse_json


MAX_ARTIFACT_BYTES = 1024 * 1024
SOURCE_ID = "matbench-citrine-v3"
PUBLISHED_PREDICTIONS_SHA256 = "b082649ebbf3d8cc1ba790532cfc599fc86857729a7438cd09d5a7445394f2aa"
NATIVE_SOURCE_SNAPSHOT_SHA256 = "38e6a6553f2a88d82e06aabdaf27ba15cc94f0854eb53207689f9d85d430230e"
ENVELOPE_FIELDS = {"action_id", "request_sha256", "code_identity", "sha256", "source_snapshot_sha256", "tool_result"}
PREDICTION_FIELDS = ("row_id", "fold", "published_prediction_mpa")
ROW_FIELDS = {*PREDICTION_FIELDS, "yield_strength_mpa", "absolute_error_mpa"}
MISSING_STAGE = "Find original processing or testing documentation defining which stage the Temperature field describes."
MISSING_SPECIMEN = "Confirm specimen identity independently of the archive match on composition and measured yield."
ABSOLUTE_ERROR = "maximum_held_out_absolute_error"
OVERPREDICTION = "maximum_held_out_overprediction"
UNDERPREDICTION = "maximum_held_out_underprediction"
DIRECTIONAL_BASES = {OVERPREDICTION, UNDERPREDICTION}
FOLDS = {f"fold_{index}" for index in range(5)}


def _require(condition, code, message):
    if not condition:
        raise ResearchError(code, message)


def _hash(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _number(value):
    return type(value) is int or (type(value) is float and isfinite(value))


def _score_result(raw):
    envelope = parse_json(raw, maximum=MAX_ARTIFACT_BYTES, code="INVALID_MATBENCH_ARTIFACT")
    _require(set(envelope) == ENVELOPE_FIELDS and all(_hash(envelope[key]) for key in (
        "request_sha256", "code_identity", "sha256", "source_snapshot_sha256"))
        and type(envelope["action_id"]) is str and re.fullmatch(r"action-[0-9a-f]{32}", envelope["action_id"]),
        "INVALID_MATBENCH_ARTIFACT", "Supply a native Matbench action artifact envelope.")
    _require(envelope["sha256"] == fingerprint({key: value for key, value in envelope.items() if key != "sha256"}),
             "EVIDENCE_CHANGED", "The saved score artifact fingerprint differs.")
    tool = envelope["tool_result"]
    _require(type(tool) is dict and tool.get("tool_id") == matbench.TOOL_ID and tool.get("status") == "completed"
             and tool.get("adapter_version") == matbench.ADAPTER_VERSION and tool.get("failure") is None
             and tool.get("new_fits") == 0 and type(tool.get("result")) is dict,
             "INVALID_MATBENCH_ARTIFACT", "The original must be a completed native published-score action.")
    evidence = {"source_snapshot_sha256": NATIVE_SOURCE_SNAPSHOT_SHA256, "origins": matbench.ORIGINS,
                "official_scorer_sha256": matbench.scoring.HASHES["scorer"],
                "steel_folds_sha256": matbench._FOLD_SHA256}
    result = tool["result"]
    _require(envelope["source_snapshot_sha256"] == NATIVE_SOURCE_SNAPSHOT_SHA256
             and tool.get("evidence_refs") == [evidence] and result.get("scope") == matbench.SCOPE
             and result.get("schema_version") == "matbench-steels-published-result-v1",
             "EVIDENCE_CHANGED", "The source, official folds or published scorer differ from the reviewed material.")
    return envelope, result


def _score_rows(result, dataset):
    truth = {f"mb-steels-{index + 1:03d}": pair[1] for index, pair in zip(dataset["index"], dataset["data"], strict=True)}
    rows, summary = result.get("held_out_predictions"), result.get("summary")
    _require(type(rows) is list and len(rows) == len(truth) == 312 and type(summary) is dict
             and summary.get("rows") == 312 and summary.get("verified_scores") == 20
             and summary.get("hashes") == matbench.scoring.HASHES,
             "INVALID_MATBENCH_ARTIFACT", "The score must contain the full published five-fold result.")
    indexed = {}
    for row in rows:
        _require(type(row) is dict and set(row) == ROW_FIELDS and type(row["row_id"]) is str
                 and row["fold"] in FOLDS
                 and row["row_id"] in truth and row["row_id"] not in indexed
                 and all(_number(row[key]) for key in ("yield_strength_mpa", "published_prediction_mpa", "absolute_error_mpa")),
                 "INVALID_MATBENCH_ARTIFACT", "The held-out rows contain invalid, missing or repeated sample identities.")
        _require(row["yield_strength_mpa"] == truth[row["row_id"]],
                 "EVIDENCE_CHANGED", "The original measured yield differs.")
        indexed[row["row_id"]] = row
    predictions = [{key: indexed[row_id][key] for key in PREDICTION_FIELDS} for row_id in sorted(indexed)]
    _require(fingerprint(predictions) == PUBLISHED_PREDICTIONS_SHA256,
             "EVIDENCE_CHANGED", "The held-out folds or published predictions differ from the pinned archive.")
    _require(all(row["absolute_error_mpa"] == abs(row["yield_strength_mpa"] - row["published_prediction_mpa"]) for row in rows),
             "EVIDENCE_CHANGED", "A stated error differs from the pinned prediction and measured yield.")
    largest = max(rows, key=lambda row: row["absolute_error_mpa"])
    worst = summary.get("worst_rows")
    _require(type(worst) is list and worst == sorted(rows, key=lambda row: -row["absolute_error_mpa"])[:5]
             and sum(row["absolute_error_mpa"] == largest["absolute_error_mpa"] for row in rows) == 1,
             "EVIDENCE_CHANGED", "The maximum-error row differs from the verified held-out predictions.")
    return indexed, largest


def _candidate(record_index, start, end, yield_strength):
    locator = {"kind": "text_lines", "value": str(start) if start == end else f"{start}-{end}"}
    temperatures = [{"name": condition["name"], "value": condition["scalars"], "unit_raw": condition["units"],
                     "unit": "°C" if condition["units"] == r"$^{\circ}$C" else condition["units"],
                     "stage": None}
                    for condition in yield_strength["conditions"] if condition["name"] == "Temperature"]
    return {"json_pointer": f"/{record_index}", "locator": locator, "line_start": start, "line_end": end,
            "yield_strength": yield_strength, "temperature_conditions": temperatures}


def signed_error(row):
    return row["published_prediction_mpa"] - row["yield_strength_mpa"]


def _selected_row(rows, largest, error_basis):
    if error_basis == ABSOLUTE_ERROR:
        return largest
    direction = 1 if error_basis == OVERPREDICTION else -1
    extreme = max(direction * signed_error(row) for row in rows.values())
    _require(extreme > 0, "MATBENCH_NO_DIRECTIONAL_ERROR", "The saved predictions have no error in the requested direction.")
    matches = [row for row in rows.values() if direction * signed_error(row) == extreme]
    _require(len(matches) == 1, "MATBENCH_DIRECTIONAL_ERROR_TIED", "Multiple rows share the requested signed error extremum.")
    return matches[0]


def locate(score_artifact, original, companion, *, diagnostic_row=None, error_basis=ABSOLUTE_ERROR, held_out_fold=None):
    """Resolve the requested error in the saved score before tracing any original."""
    envelope, result = _score_result(score_artifact)
    _require(error_basis in DIRECTIONAL_BASES | {ABSOLUTE_ERROR} and (diagnostic_row is None or error_basis == ABSOLUTE_ERROR)
             and (held_out_fold is None or (held_out_fold in FOLDS and error_basis in DIRECTIONAL_BASES)),
             "INVALID_MATBENCH_ROW", "Use one score-derived error objective or a diagnostic row.")
    dataset = json.loads(gzip.decompress(matbench._dataset()))
    rows, largest = _score_rows(result, dataset)
    eligible = rows if held_out_fold is None else {key: row for key, row in rows.items() if row["fold"] == held_out_fold}
    row_id = _selected_row(eligible, largest, error_basis)["row_id"] if diagnostic_row is None else diagnostic_row
    _require(type(row_id) is str and row_id in rows, "INVALID_MATBENCH_ROW", "Use a row in the completed held-out score artifact.")
    try:
        trace = citrine.exact_matches(dataset, companion, original, [row_id])
    except ValueError as error:
        raise ResearchError("EVIDENCE_CHANGED", "The fixed Citrine original or companion archive differs.") from error
    case = trace["cases"][row_id]
    matches = {match["json_index"]: match["yield_strength"] for match in case["exact_citrine_matches"]}
    candidates = [_candidate(index, start, end, matches[index])
                  for index, start, end, _ in citrine.records_with_lines(original, set(matches))] if matches else []
    selection = None
    questions = [MISSING_SPECIMEN]
    if len(candidates) == 1:
        item = candidates[0]
        status, code = "selection_ready", "EXACT_CITRINE_ARCHIVE_MATCH"
        selection = {"id": row_id + "-citrine-original", "source_id": SOURCE_ID, "locator": item["locator"],
                     "claim": f"Citrine v3 {item['json_pointer']} is the exact retrospective archive match for {row_id}."}
        if item["temperature_conditions"]:
            questions.append(MISSING_STAGE)
    elif candidates:
        status, code = "waiting", "MULTIPLE_EXACT_CITRINE_MATCHES"
        questions.append("Find an independent original specimen identifier to distinguish all exact candidates.")
    else:
        status, code = "waiting", "NO_EXACT_CITRINE_MATCH"
        questions.append("Find the matching original test or processing record outside this frozen Citrine archive.")
    return {"schema_version": "matbench-original-locator-v1", "status": status, "code": code,
            "selection_basis": error_basis if diagnostic_row is None else "diagnostic_held_out_row",
            **({"requested_fold": held_out_fold} if held_out_fold else {}),
            "row_id": row_id, "row": rows[row_id], "largest_error_row_id": largest["row_id"],
            "score": {"action_id": envelope["action_id"], "artifact_sha256": sha256(score_artifact).hexdigest(),
                      "result_sha256": envelope["sha256"], "source_snapshot_sha256": envelope["source_snapshot_sha256"]},
            "original": {"source_id": SOURCE_ID, **trace["citrine"]}, "companion": trace["companion"],
            "matbench_dataset_sha256": matbench.scoring.HASHES["data"], "match_fields": trace["match_fields"],
            "match_scope": "retrospective_composition_and_measured_yield", "candidates": candidates,
            "selection": selection, "remaining_questions": questions, "scientific_validation": False}


def evidence_template(located):
    if located["selection"] is None:
        return None
    source = {"id": SOURCE_ID, "file_name": "citrine-v3-original.txt", "url": citrine.CITRINE,
              "media_type": "text/plain", "license_note": "Citrine version 3 original archive, provided for source review."}
    return {"source": source, "selections": [located["selection"]], "remaining_questions": located["remaining_questions"]}
