"""Preview an original Citrine selection for a frozen, waiting Matbench project."""

import base64
from hashlib import sha256

from . import matbench_citrine as citrine, matbench_original_locator as locator, matbench_steels_adapter as matbench
from . import workbench_research_start as intake, workbench_research_supply as supply
from .contracts import ResearchError, identifier
from .research_project import require


FIELDS = {"adaptive_request_id", "original_base64", "companion_base64"}
MAX_REQUEST_BYTES = 4 * ((citrine.CITRINE_BYTES + 2) // 3 + (citrine.COMPANION_BYTES + 2) // 3) + 4096


def _original_bytes(encoded, size):
    require(type(encoded) is str and len(encoded) == 4 * ((size + 2) // 3),
            "INVALID_SOURCE", "Supply the complete original archive as bounded base64.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise ResearchError("INVALID_SOURCE", "Use valid base64 for the original archive.") from None
    require(len(raw) == size, "INVALID_SOURCE", "The original archive size differs from the reviewed input.")
    return raw


def _active_waiting_project(manager, adaptive_id, project_id):
    with manager._connect(readonly=True) as connection:
        _, project = manager._project(connection, project_id, active=True)
        require(supply._owner(connection, adaptive_id) is None, "SUPPLY_ALREADY_ACCEPTED",
                "This study already has a completed or recoverable source request.")
    return project


def _evidence_template(located):
    if located["selection"] is None:
        return None
    source = {"id": locator.SOURCE_ID, "file_name": "citrine-v3-original.txt", "url": citrine.CITRINE,
              "media_type": "text/plain", "license_note": "Citrine version 3 original archive, provided for source review."}
    return {"source": source, "selections": [located["selection"]], "remaining_questions": located["remaining_questions"]}


def preview(manager, body, *, artifact_reader):
    require(type(body) is dict and set(body) == FIELDS, "INVALID_REQUEST",
            "Send the waiting adaptive request and the complete original and companion archives.")
    adaptive_id = identifier(body["adaptive_request_id"], "adaptive_request_id")
    waiting = intake.read_record(manager, adaptive_id)
    parent, expected_sha256 = supply._parent_inputs(waiting)
    require(parent["selection"]["method_id"] == matbench.TOOL_ID, "SUPPLY_NOT_AVAILABLE",
            "This locator is defined for the native Matbench published-score workflow.")
    require(expected_sha256 == citrine.CITRINE_SHA, "INVALID_SOURCE_SELECTION",
            "The waiting project must authorize the exact reviewed Citrine version 3 archive.")
    original = _original_bytes(body["original_base64"], citrine.CITRINE_BYTES)
    companion = _original_bytes(body["companion_base64"], citrine.COMPANION_BYTES)
    require(sha256(original).hexdigest() == expected_sha256, "INVALID_SOURCE_SELECTION",
            "The uploaded original bytes do not match the SHA-256 in the waiting grant.")

    project = _active_waiting_project(manager, adaptive_id, parent["project_id"])
    state = project.status()
    waiting_snapshot = parent["batch"]["snapshot_ref"]
    require(state["snapshot_ref"] == waiting_snapshot, "STALE_STATE",
            "The active Matbench project changed after its original evidence stop.")
    first = parent["batch"]["steps"][0]
    require(first["method_id"] == matbench.TOOL_ID and first["status"] == "completed"
            and state["source_scope"] == matbench.SCOPE
            and state["source_snapshot_sha256"] == parent["selection"]["source_snapshot_sha256"],
            "EVIDENCE_CHANGED", "The active project no longer has the frozen Matbench score and source binding.")
    score_action = first["parent"]["result"]["child"]["id"]
    raw = artifact_reader(project, state, score_action)
    located = locator.locate(raw, original, companion)
    current = _active_waiting_project(manager, adaptive_id, parent["project_id"])
    require(current.root == project.root and current.status()["snapshot_ref"] == waiting_snapshot, "STALE_STATE",
            "The waiting Matbench project changed while the original was being located.")
    return {**located, "adaptive_request_id": adaptive_id, "project_id": state["id"],
            "waiting_snapshot_ref": waiting_snapshot, "expected_source_sha256": expected_sha256,
            "evidence_template": _evidence_template(located)}
