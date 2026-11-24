"""Publish a local report at a saved native research stop without executing research."""
from hashlib import sha256
import json
from urllib.parse import quote
from uuid import uuid4

from .contracts import ResearchError, canonical, fingerprint, identifier
from .research_project import require, safe_path
from .project_private_oks import is_private_project
from .research_answer_report import PROFILE
from . import workbench_research_start as start, workbench_research_supply as supply


FILES = ("report.pdf", "report.md", "report.json", "input.json")
CONCLUSION = "research-result.json"
SCHEMA = "local-research-delivery-v1"


def _conclusion(result, delivery):
    batch = result["batch"]
    content = {"schema_version": "local-research-result-v1", "project_id": result["project_id"],
               "request_id": result["request_id"], "batch_request_id": result["batch_request_id"],
               "snapshot_ref": delivery["snapshot_ref"], "kind": delivery["kind"], "batch_status": result["status"],
               "stop": batch["stop"], "usage": batch["usage"], "remaining_questions": batch["remaining_questions"],
               "scientific_validation": False}
    content["steps"] = [{**{key: step[key] for key in ("ordinal", "method_id", "status", "reason", "based_on_action_id",
                                                       "plan_update", "observation_refs") if key in step},
                         "action_id": (((step.get("parent") or {}).get("result") or {}).get("child") or {}).get("id")}
                        for step in batch["steps"]]
    content.update({key: batch[key] for key in ("research_plan", "outcome", "original_resolution") if key in batch})
    knowledge = batch.get("knowledge") or {}
    if knowledge.get("evidence"):
        content["evidence"] = knowledge["evidence"]
    library = result.get("library") or {}
    if library:
        content["library"] = {key: library[key] for key in ("entry_id", "resolution_sha256", "source", "raw_reference", "original")
                              if key in library}
    return canonical(content).encode("utf-8")


def _public(delivery):
    body = delivery["body"]
    view = {key: delivery[key] for key in ("status", "kind", "research_stop_code", "snapshot_ref", "resumable")}
    view.update(project_id=body["project_id"], report_request_id=body["request_id"])
    if delivery.get("failure_code"):
        view["failure_code"] = delivery["failure_code"]
    base = "/api/local-workbench/research-delivery/" + quote(delivery["parent_request_id"], safe="") + "/"
    files = {CONCLUSION: delivery["conclusion"]}
    if delivery["status"] == "available":
        files.update(delivery["manifest"]["files"])
    view.update(downloads={name: base + name for name in files}, files=files)
    return view


def _attach(record, delivery):
    record["delivery"] = delivery
    record["result"]["delivery"] = _public(delivery)


def _kind(result):
    stop = result["batch"]["stop"]["code"]
    if stop == "ACTION_LIMIT":
        return "action_limit"
    if result["status"] == "waiting":
        return "partial_waiting"
    if result["status"] == "completed" and stop == "RESEARCH_OBJECTIVE_MET":
        return "completed"
    return "checkpoint"


def enroll(manager, con, record):
    """Freeze the delivery and reserve its export ID alongside the terminal native result."""
    result = record["result"]
    if record["status"] != "completed" or result["status"] == "needs_review" or not any(
            step["status"] == "completed" for step in result["batch"]["steps"]):
        return
    snapshot = result["batch"]["snapshot_ref"]
    parent = result["request_id"]
    _, project = manager._project(con, result["project_id"], active=True)
    state = project.status()
    body = {"request_id": "research-delivery-" + uuid4().hex,
            "project_id": state["id"], "expected_state_version": state["state_version"]}
    delivery = {"schema_version": SCHEMA, "parent_request_id": parent, "body": body, "snapshot_ref": snapshot,
                "research_stop_code": result["batch"]["stop"]["code"], "kind": _kind(result), "status": "pending", "resumable": True}
    content = _conclusion(result, delivery)
    delivery["conclusion"] = {"bytes": len(content), "sha256": sha256(content).hexdigest()}
    if type(result["batch"].get("outcome")) is dict:
        delivery["report_presentation"] = PROFILE
    try:
        require(state["snapshot_ref"] == snapshot, "STALE_STATE", "The research snapshot changed before preparing its report.")
        manager._pending_export(con, state["id"], body["request_id"], delivery_snapshot=snapshot)
        manager._accept_report(con, project, state, body, fingerprint(body), delivery_parent=parent)
    except ResearchError as error:
        delivery.update(status="unavailable", resumable=False, failure_code=error.code)
    _attach(record, delivery)


def _parent(con, parent_id):
    row = con.execute("SELECT command FROM requests WHERE id=?", (parent_id,)).fetchone()
    require(row is not None and row["command"] in {start.COMMAND, supply.COMMAND},
            "ARTIFACT_NOT_FOUND", "No native research request matches this delivery.")
    module = start if row["command"] == start.COMMAND else supply
    loaded = module._load(con, parent_id)
    return (loaded[0] if module is start else loaded), module


def _binding(record, parent_id):
    delivery = record.get("delivery")
    require(type(delivery) is dict, "ARTIFACT_NOT_FOUND", "This saved study has no automatic delivery.")
    result, body = record["result"], delivery["body"]
    require(record["status"] == "completed" and delivery["schema_version"] == SCHEMA and delivery["parent_request_id"] == parent_id
            and body["project_id"] == result["project_id"] and delivery["snapshot_ref"] == result["batch"]["snapshot_ref"]
            and delivery["kind"] == _kind(result) and delivery["research_stop_code"] == result["batch"]["stop"]["code"]
            and delivery.get("report_presentation") in (None, PROFILE)
            and result["delivery"] == _public(delivery), "EVIDENCE_CHANGED", "The original report authorization or research stop changed.")
    return delivery


def authorize_export(con, parent_id, body, state):
    record, _ = _parent(con, parent_id)
    delivery = _binding(record, parent_id)
    require(delivery["body"] == body and delivery["status"] in {"pending", "needs_review", "available"},
            "EVIDENCE_CHANGED", "Use the original native report request and owner.")
    require(delivery["snapshot_ref"] == state["snapshot_ref"] and body["expected_state_version"] == state["state_version"],
            "STALE_STATE", "The original research snapshot is no longer current for rendering.")
    if delivery.get("report_presentation") == PROFILE:
        raw = _verified_conclusion(record, delivery)
        return {**delivery, "report_conclusion": {"value": json.loads(raw), "sha256": delivery["conclusion"]["sha256"],
                                                   "private": is_private_project(con, body["project_id"])}}
    return delivery


def _verified_conclusion(record, delivery):
    raw = _conclusion(record["result"], delivery)
    require(delivery["conclusion"] == {"bytes": len(raw), "sha256": sha256(raw).hexdigest()},
            "EVIDENCE_CHANGED", "The original research result bytes changed.")
    return raw


def finish(manager, result):
    """Run or recover the reserved export after the research writer has been released."""
    if not (result.get("delivery") or {}).get("resumable"):
        return result
    parent_id = result["request_id"]
    with manager._connect(readonly=True) as con:
        record, _ = _parent(con, parent_id)
        delivery = _binding(record, parent_id)
    if not delivery["resumable"]:
        return dict(record["result"], replayed=result["replayed"])
    try:
        output = manager._export(delivery["body"], delivery_parent=parent_id)
        manifest, failure = output["manifest"], None
    except ResearchError as error:
        if error.code == "PROJECT_BUSY":
            return result
        manifest, failure = None, error.code
    try:
        with manager._writer(), manager._connect() as con:
            record, module = _parent(con, parent_id)
            current = _binding(record, parent_id)
            require(current["body"] == delivery["body"], "EVIDENCE_CHANGED", "The reserved export request changed.")
            if current["status"] != "available":
                if manifest is not None:
                    require(manifest["project_snapshot_ref"] == current["snapshot_ref"] and manifest["project_id"] == current["body"]["project_id"],
                            "EVIDENCE_CHANGED", "The published report belongs to a different research snapshot.")
                    current.update(status="available", resumable=False, manifest=manifest)
                    current.pop("failure_code", None)
                else:
                    current.update(status="needs_review", resumable=True, failure_code=failure)
                _attach(record, current)
                module._save(manager, con, record)
    except ResearchError as error:
        if error.code == "PROJECT_BUSY":
            return result
        raise
    return dict(record["result"], replayed=result["replayed"])


def download(manager, parent_id, filename, *, read_file):
    """Return an exact saved stage report from its active owner, including past stages."""
    identifier(parent_id)
    require(filename in (*FILES, CONCLUSION), "ARTIFACT_NOT_FOUND", "Choose an allowed saved report file.")
    with manager._connect(readonly=True) as con:
        record, _ = _parent(con, parent_id)
        delivery = _binding(record, parent_id)
        require(manager._active(con) == delivery["body"]["project_id"],
                "ARTIFACT_NOT_FOUND", "Select the owning project to download its saved report.")
        if filename != CONCLUSION:
            require(delivery["status"] == "available", "ARTIFACT_NOT_FOUND", "The report is not available yet.")
            export = manager._old(con, delivery["body"], fingerprint(delivery["body"]))
            require(export is not None and export["status"] == "completed" and export["intent"].get("delivery_parent") == parent_id
                    and export["result"]["manifest"] == delivery["manifest"], "EVIDENCE_CHANGED", "The saved export receipt differs from its research delivery.")
    if filename == CONCLUSION:
        raw = _verified_conclusion(record, delivery)
    else:
        slot = fingerprint(delivery["body"])
        manifest = manager._verify_report(slot, delivery["manifest"])
        raw = read_file(safe_path(manager.root / "reports" / slot), manifest, filename)
    with manager._connect(readonly=True) as con:
        require(manager._active(con) == delivery["body"]["project_id"], "ARTIFACT_NOT_FOUND", "The active project changed during download.")
    return raw
