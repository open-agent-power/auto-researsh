"""Verify literal values in the saved Citrine original from a native Matbench score."""

from decimal import Decimal
import gzip
from hashlib import sha256
import json
import re

from . import matbench_citrine as citrine, matbench_original_locator as locator, matbench_steels_adapter as matbench
from . import source_evidence_adapter
from .contracts import ResearchError
from .research_project import require
from .research_recipe import parse_json
from .source_claim_verification import _UnconfirmedReadback, _binding_valid, _bound_extraction, _require


SCHEMA = "matbench-original-field-verification-v1"
ROW_ID = "mb-steels-101"
RECORD_INDEX = 542
JSON_POINTER = f"/{RECORD_INDEX}"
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


def _bind_score(project, receipt):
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
    return first, observed[0]["values"]["worst_rows"][0]


def _bind_locator_score(located, first, maximum):
    score = located["score"]
    _require(type(score) is dict and score.get("action_id") == first["id"]
             and score.get("result_sha256") == first["result_sha256"]
             and score.get("source_snapshot_sha256") == first["source_snapshot_sha256"]
             and located["row"] == maximum, "locator_score")


def _bind_saved_score(raw, first, maximum):
    envelope, result = locator._score_result(raw)
    _require(envelope["action_id"] == first["id"] and envelope["sha256"] == first["result_sha256"]
             and envelope["request_sha256"] == first["request_sha256"]
             and envelope["code_identity"] == first["code_identity"], "saved_score_artifact")
    dataset = json.loads(gzip.decompress(matbench._dataset()))
    _, largest = locator._score_rows(result, dataset)
    _require(largest == maximum, "maximum_error_row")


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


def _record_fields(source_bytes, extraction, candidate, *, pointer=JSON_POINTER, original_lines=ORIGINAL_LINES, require_temperature=True):
    index = int(pointer[1:])
    _, start, end, record_text = next(citrine.records_with_lines(source_bytes, {index}))
    selected_text = extraction["text"].strip().removesuffix(",")
    lines = str(start) if start == end else f"{start}-{end}"
    _require(lines == original_lines["value"] and selected_text == record_text, "original_record_text")
    record = parse_json(record_text.encode(), maximum=32 * 1024, code="INVALID_SAVED_MATBENCH_SOURCE")
    found = [(index, prop) for index, prop in enumerate(record["properties"]) if prop["name"] == "Yield strength, YS"]
    _require(len(found) == 1 and found[0][1]["units"] == "MPa"
             and (candidate is None or found[0][1] == candidate.get("yield_strength")),
             "yield_strength_field")
    property_index, strength = found[0]
    owner = f"{pointer}/properties/{property_index}"
    fields = {"yield_strength": {"name": strength["name"], "value": strength["scalars"], "unit": strength["units"],
                                 "json_pointer": owner + "/scalars"}}
    temperatures = [(index, item) for index, item in enumerate(strength["conditions"]) if item["name"] == "Temperature"]
    if not require_temperature and (len(temperatures) != 1 or temperatures[0][1]["units"] != r"$^{\circ}$C"):
        return fields
    _require(len(temperatures) == 1 and temperatures[0][1]["units"] == r"$^{\circ}$C", "temperature_field")
    temperature_index, temperature = temperatures[0]
    projected_temperature = {"name": temperature["name"], "value": temperature["scalars"], "unit": "°C",
                             "unit_raw": temperature["units"], "stage": None}
    _require(candidate is None or candidate.get("temperature_conditions") == [projected_temperature], "locator_temperature_field")
    fields["temperature"] = {**projected_temperature, "json_pointer": f"{owner}/conditions/{temperature_index}/scalars",
                             "attached_to": owner}
    return fields


def _directional_selection(source_bytes, companion_bytes, score_artifact, score, maximum, saved, binding, error_basis, held_out_fold):
    _require(type(saved) is dict and type(score_artifact) is bytes and type(companion_bytes) is bytes, "directional_score_and_originals")
    _bind_saved_score(score_artifact, score, maximum)
    located = locator.locate(score_artifact, source_bytes, companion_bytes, error_basis=error_basis, held_out_fold=held_out_fold)
    candidates = located["candidates"]
    _require(located["status"] == "selection_ready" and len(candidates) == 1, "directional_original_available")
    coordinates = [{key: item[key] for key in ("json_pointer", "locator")} for item in candidates]
    _require(saved == located or saved == {**located, "candidates": coordinates}, "directional_locator_receipt")
    selection = located["selection"]
    _require(located["original"]["source_id"] == binding["source_id"] == selection["source_id"]
             and located["original"]["sha256"] == binding["source_sha256"]
             and selection["id"] == binding["selection_id"] and selection["locator"] == binding["locator"],
             "directional_original_selection")
    return located["row_id"], candidates[0]


def _claim_outcome(fields, claim):
    if claim is None:
        return "supported", "archive_fields_verified"
    if claim["field"] not in fields:
        return "waiting", "archive_field_unconfirmed"
    actual = fields[claim["field"]]
    if claim["unit"] != actual["unit"]:
        return "rejected", "unit_mismatch"
    if Decimal(claim["value"]) != Decimal(actual["value"]):
        return "rejected", "value_mismatch"
    if claim["scope"] == "archive_field":
        return "supported", "archive_field_verified"
    return "waiting", "specimen_identity_unconfirmed" if claim["scope"] == "specimen_identity" else "temperature_stage_unreported"


def verify_saved_matbench_fields(project, artifact, receipt, source_bytes, *, binding, locator_receipt=None, score_artifact=None,
                                 claim=None, companion_bytes=None, error_basis=locator.ABSOLUTE_ERROR, held_out_fold=None):
    """Return literal fields only from the native archived score-to-Citrine binding.

    The caller loads the saved project, action artifact, receipt and raw original
    from host storage. The native source task and the reviewed record are checked
    against either the saved native score artifact or the supplied locator data.
    """
    if claim is not None and not _claim_valid(claim):
        return _waiting("invalid_claim")
    directional = error_basis in locator.DIRECTIONAL_BASES
    try:
        _require(held_out_fold is None or directional, "directional_fold_scope")
        _require(_binding_valid(binding), "binding")
        extraction, observation_id = _bound_extraction(project, artifact, receipt, source_bytes, binding)
        score, maximum = _bind_score(project, receipt)
        if directional:
            row_id, candidate = _directional_selection(source_bytes, companion_bytes, score_artifact, score, maximum,
                                                       locator_receipt, binding, error_basis, held_out_fold)
            pointer = candidate["json_pointer"]
            fields = _record_fields(source_bytes, extraction, candidate, pointer=pointer, original_lines=candidate["locator"],
                                    require_temperature=False)
        else:
            _require(binding["source_sha256"] == citrine.CITRINE_SHA and binding["locator"] == ORIGINAL_LINES,
                     "reviewed_original_selection")
            row_id, pointer, candidate = ROW_ID, JSON_POINTER, None
            if locator_receipt is not None:
                candidate = _bind_original(locator_receipt, binding)
                _bind_locator_score(locator_receipt, score, maximum)
            if score_artifact is not None:
                _bind_saved_score(score_artifact, score, maximum)
                if locator_receipt is not None:
                    _require(sha256(score_artifact).hexdigest() == locator_receipt["score"]["artifact_sha256"], "locator_score_artifact")
                    if set(candidate) == {"json_pointer", "locator"}:
                        candidate = None  # The native batch retains a coordinate-only projection.
            _require(locator_receipt is not None or score_artifact is not None, "native_score_binding")
            fields = _record_fields(source_bytes, extraction, candidate)
    except _UnconfirmedReadback as error:
        return _waiting("identity_unconfirmed", str(error))
    except (AttributeError, IndexError, KeyError, StopIteration, TypeError, ValueError, ResearchError, RecursionError):
        return _waiting("invalid_readback")
    status, reason = _claim_outcome(fields, claim)
    citation = {**binding, "observation_id": observation_id, "source_url": citrine.CITRINE,
                "record_json_pointer": pointer, "row_id": row_id,
                "score_action_id": score["id"], "score_result_sha256": score["result_sha256"]}
    if directional:
        citation["selection_basis"] = error_basis
    if held_out_fold is not None:
        citation["requested_fold"] = held_out_fold
    temperature = fields.get("temperature")
    stage_description = (f"与同一试验、炉次或试样绑定的原表表头、工序记录或拉伸试验记录，注明 {temperature['value']} °C 属于哪个阶段。"
                         if temperature else "与同一试验、炉次或试样绑定、明确记录温度字段的原件。")
    interpretation = {
        "temperature_stage": {"status": "waiting", "missing_evidence": locator.MISSING_STAGE,
            "requested_original": {"kind": "row_bound_processing_or_test_record",
                "description": stage_description}},
        "specimen_identity": {"status": "waiting", "missing_evidence": locator.MISSING_SPECIMEN,
            "requested_original": {"kind": "dataset_row_to_primary_source_crosswalk",
                "description": f"发布者的逐行出处表，将 Citrine v3 {pointer} 对应到原试验报告表行、炉次或试样编号。"}},
    }
    dataset_records = {"label": "查找待补原件 · Citrine 官方数据目录", "url": "https://citrination.com/datasets/153092/show_files/"}
    return {"schema_version": SCHEMA, "status": status, "reason": reason, "claim": claim,
            "fields": fields, "citation": citation, "interpretation": interpretation, "dataset_records": dataset_records,
            "scientific_validation": False, "new_tool_calls": 0, "new_source_actions": 0}


def read_project_fields(project, state, source_action_id, *, artifact_reader, receipt_reader, locator_receipt=None,
                        companion_bytes=None, error_basis=locator.ABSOLUTE_ERROR, held_out_fold=None):
    """Read an already committed source action and score without dispatching another action."""
    actions = state["actions"]
    if state["source_scope"] != matbench.SCOPE or not actions or actions[0]["command"] != matbench.TOOL_ID:
        return _waiting("unsupported_source_scope")
    artifact = parse_json(artifact_reader(project, state, source_action_id), maximum=8 * 1024 * 1024, code="EVIDENCE_CHANGED")
    tool = artifact["tool_result"]
    if tool["tool_id"] != source_evidence_adapter.GENERIC_TOOL_ID:
        return _waiting("unsupported_source_action")
    saved = tool["result"]
    expected = ORIGINAL_LINES
    if error_basis in locator.DIRECTIONAL_BASES:
        expected = ((locator_receipt or {}).get("selection") or {}).get("locator")
    matched = [item for item in saved["selections"]
               if item["locator"] == expected and item["source"]["sha256"] == citrine.CITRINE_SHA]
    if len(matched) != 1:
        return _waiting("identity_unconfirmed", "reviewed_original_selection")
    selection = matched[0]
    digest, source = saved["receipt_snapshot_sha256"], selection["source"]
    receipt, assets = receipt_reader(project, state, digest)
    binding = {"project_id": state["id"], "snapshot_ref": state["snapshot_ref"], "action_id": source_action_id,
               "receipt_snapshot_sha256": digest, "source_id": source["id"], "source_sha256": source["sha256"],
               "selection_id": selection["id"], "locator": selection["locator"],
               "exact_text_sha256": sha256(selection["extraction"]["text"].encode()).hexdigest()}
    score_artifact = artifact_reader(project, state, actions[0]["id"])
    verified = verify_saved_matbench_fields(state, artifact, receipt, assets[source["id"]], binding=binding,
                                            score_artifact=score_artifact, locator_receipt=locator_receipt,
                                            companion_bytes=companion_bytes, error_basis=error_basis, held_out_fold=held_out_fold)
    require(project.status()["snapshot_ref"] == state["snapshot_ref"], "STALE_STATE",
            "The project changed while verifying its archived Matbench fields.")
    return verified


def read_batch_fields(manager, batch_request_id, source_action_id, *, artifact_reader, receipt_reader):
    """Resolve a terminal native batch and its original artifacts from the host."""
    record = manager.recipe_batch_record(batch_request_id)
    result = record.get("result") or {}
    batch = result.get("batch") or {}
    located = batch.get("original_resolution")
    saved_basis = (located or {}).get("selection_basis", locator.ABSOLUTE_ERROR)
    saved_fold = (located or {}).get("requested_fold")
    directional = saved_basis in locator.DIRECTIONAL_BASES
    stop = batch.get("stop", {}).get("code")
    literal_checkpoint = (result.get("status") == "waiting" and (stop == "MATBENCH_ORIGINAL_INTERPRETATION_REQUIRED"
                          or (directional and stop == "MATBENCH_ORIGINAL_FIELD_UNCONFIRMED")))
    if record["status"] != "completed" or (result.get("status") != "completed" and not literal_checkpoint):
        return _waiting("source_run_incomplete")
    companion = None
    if "deferred_matbench" in record["intent"]:
        from . import workbench_matbench_objective as objective
        basis, _, fold = objective.requested_archive_fields(record["body"]["question"])
        if (directional or fold is not None) and (basis, fold) != (saved_basis, saved_fold):
            return _waiting("identity_unconfirmed", "directional_objective")
        if directional:
            companion = manager._deferred_matbench_assets(record).companion
    project, state = manager.recipe_batch_action_binding(batch_request_id, source_action_id)
    return read_project_fields(project, state, source_action_id, artifact_reader=artifact_reader, receipt_reader=receipt_reader,
                               locator_receipt=located, companion_bytes=companion, error_basis=saved_basis, held_out_fold=saved_fold)
