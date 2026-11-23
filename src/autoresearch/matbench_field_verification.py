"""Verify literal values in the saved original for the pinned native Matbench maximum error."""

from decimal import Decimal
import re

from . import matbench_citrine as citrine, matbench_original_locator as locator, matbench_steels_adapter as matbench
from .contracts import ResearchError
from .research_recipe import parse_json
from .source_claim_verification import _UnconfirmedReadback, _binding_valid, _bound_extraction, _require


SCHEMA = "matbench-original-field-verification-v1"
ROW_ID = "mb-steels-101"
RECORD_INDEX = 542
JSON_POINTER = "/542"
ORIGINAL_LINES = {"kind": "text_lines", "value": "51047-51141"}
_FIELDS = {"temperature", "yield_strength"}
_INTERPRETATION_SCOPES = {"test_stage", "processing_stage", "specimen_identity"}
_DECIMAL = re.compile(r"-?[0-9]{1,9}(?:\.[0-9]{1,9})?\Z")


def _waiting(reason, field=None):
    return {"schema_version": SCHEMA, "status": "waiting", "reason": reason, "binding_issue": field,
            "fields": {}, "citation": None, "interpretation": None, "scientific_validation": False,
            "new_tool_calls": 0, "new_source_actions": 0}


def _claim_valid(claim):
    return (type(claim) is dict and set(claim) == {"field", "value", "unit", "scope"}
            and all(type(claim[key]) is str for key in claim)
            and claim["field"] in _FIELDS and _DECIMAL.fullmatch(claim["value"]) is not None
            and 0 < len(claim["unit"]) <= 24 and claim["scope"] in _INTERPRETATION_SCOPES | {"archive_field"})


def _bind_score(project, receipt, located):
    scope = project.get("source_scope", project.get("domain_scope"))
    _require(scope == matbench.SCOPE and bool(project["actions"]), "matbench_project")
    first = project["actions"][0]
    _require(first["project_id"] == project["id"] and first["command"] == matbench.TOOL_ID and first["status"] == "completed"
             and first["source_snapshot_sha256"] == locator.NATIVE_SOURCE_SNAPSHOT_SHA256
             and receipt["task_ref"]["based_on_action_id"] == first["id"], "native_score_action")
    observed = [item for item in first["observations"]
                if item["producer"] == matbench.TOOL_ID and item["kind"] == "matbench_published_score"
                and item["outcome"] == "published_scores_verified" and item["action_id"] == first["id"]]
    _require(len(observed) == 1 and observed[0]["values"]["worst_rows"][0]["row_id"] == ROW_ID, "maximum_error_row")
    score = located["score"]
    _require(type(score) is dict and score.get("action_id") == first["id"]
             and score.get("result_sha256") == first["result_sha256"]
             and score.get("source_snapshot_sha256") == first["source_snapshot_sha256"]
             and located["row"] == observed[0]["values"]["worst_rows"][0], "locator_score")
    return first


def _bind_original(located, binding):
    _require(type(located) is dict and located.get("schema_version") == "matbench-original-locator-v1"
             and located.get("status") == "selection_ready" and located.get("code") == "EXACT_CITRINE_ARCHIVE_MATCH"
             and located.get("selection_basis") == "maximum_held_out_absolute_error"
             and located.get("row_id") == located.get("largest_error_row_id") == ROW_ID
             and located.get("matbench_dataset_sha256") == matbench.scoring.HASHES["data"]
             and located.get("match_scope") == "retrospective_composition_and_measured_yield",
             "locator_receipt")
    original, companion = located["original"], located["companion"]
    _require(original["sha256"] == binding["source_sha256"] == citrine.CITRINE_SHA
             and original["source_id"] == binding["source_id"] == locator.SOURCE_ID
             and companion["sha256"] == citrine.COMPANION_SHA, "locator_source_sha256")
    selection, candidates = located["selection"], located["candidates"]
    _require(type(selection) is dict and selection.get("id") == binding["selection_id"] == ROW_ID + "-citrine-original"
             and selection.get("source_id") == binding["source_id"]
             and selection.get("locator") == binding["locator"] == ORIGINAL_LINES, "locator_selection")
    _require(type(candidates) is list and len(candidates) == 1 and type(candidates[0]) is dict
             and candidates[0].get("json_pointer") == JSON_POINTER and candidates[0].get("locator") == ORIGINAL_LINES,
             "locator_record")
    return candidates[0]


def _record_fields(source_bytes, extraction, candidate):
    _, start, end, record_text = next(citrine.records_with_lines(source_bytes, {RECORD_INDEX}))
    selected_text = extraction["text"].strip().removesuffix(",")
    _require(f"{start}-{end}" == ORIGINAL_LINES["value"] and selected_text == record_text, "original_record_text")
    record = parse_json(record_text.encode(), maximum=32 * 1024, code="INVALID_SAVED_MATBENCH_SOURCE")
    found = [(index, prop) for index, prop in enumerate(record["properties"]) if prop["name"] == "Yield strength, YS"]
    _require(len(found) == 1 and found[0][1]["units"] == "MPa" and found[0][1] == candidate.get("yield_strength"),
             "yield_strength_field")
    property_index, strength = found[0]
    owner = f"{JSON_POINTER}/properties/{property_index}"
    temperatures = [(index, item) for index, item in enumerate(strength["conditions"]) if item["name"] == "Temperature"]
    _require(len(temperatures) == 1 and temperatures[0][1]["units"] == r"$^{\circ}$C", "temperature_field")
    temperature_index, temperature = temperatures[0]
    projected_temperature = {"name": temperature["name"], "value": temperature["scalars"], "unit": "°C",
                             "unit_raw": temperature["units"], "stage": None}
    _require(candidate.get("temperature_conditions") == [projected_temperature], "locator_temperature_field")
    return {"yield_strength": {"name": strength["name"], "value": strength["scalars"], "unit": strength["units"],
                               "json_pointer": owner + "/scalars"},
            "temperature": {**projected_temperature, "json_pointer": f"{owner}/conditions/{temperature_index}/scalars",
                            "attached_to": owner}}


def _claim_outcome(fields, claim):
    if claim is None:
        return "supported", "archive_fields_verified"
    actual = fields[claim["field"]]
    if claim["unit"] != actual["unit"]:
        return "rejected", "unit_mismatch"
    if Decimal(claim["value"]) != Decimal(actual["value"]):
        return "rejected", "value_mismatch"
    if claim["scope"] == "archive_field":
        return "supported", "archive_field_verified"
    return "waiting", "specimen_identity_unconfirmed" if claim["scope"] == "specimen_identity" else "temperature_stage_unreported"


def verify_saved_matbench_fields(project, artifact, receipt, source_bytes, *, binding, locator_receipt, claim=None):
    """Return literal fields only from the native archived score-to-Citrine binding.

    The caller loads the saved project, action artifact, receipt and raw original
    from host storage. Locator data is checked against the reviewed maximum-error
    row, the native source task and the original selected record.
    """
    if claim is not None and not _claim_valid(claim):
        return _waiting("invalid_claim")
    try:
        _require(_binding_valid(binding), "binding")
        extraction, observation_id = _bound_extraction(project, artifact, receipt, source_bytes, binding)
        candidate = _bind_original(locator_receipt, binding)
        score = _bind_score(project, receipt, locator_receipt)
        fields = _record_fields(source_bytes, extraction, candidate)
    except _UnconfirmedReadback as error:
        return _waiting("identity_unconfirmed", str(error))
    except (AttributeError, IndexError, KeyError, StopIteration, TypeError, ValueError, ResearchError, RecursionError):
        return _waiting("invalid_readback")
    status, reason = _claim_outcome(fields, claim)
    citation = {**binding, "observation_id": observation_id, "source_url": citrine.CITRINE,
                "record_json_pointer": JSON_POINTER, "row_id": ROW_ID,
                "score_action_id": score["id"], "score_result_sha256": score["result_sha256"]}
    interpretation = {
        "temperature_stage": {"status": "waiting", "missing_evidence": locator.MISSING_STAGE},
        "specimen_identity": {"status": "waiting", "missing_evidence": locator.MISSING_SPECIMEN},
    }
    return {"schema_version": SCHEMA, "status": status, "reason": reason, "claim": claim,
            "fields": fields, "citation": citation, "interpretation": interpretation,
            "scientific_validation": False, "new_tool_calls": 0, "new_source_actions": 0}
