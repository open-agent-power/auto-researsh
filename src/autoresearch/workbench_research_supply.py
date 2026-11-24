"""Continue a waiting adaptive study with the exact original it requested."""
from contextlib import nullcontext

import re

from . import method_registry as registry, workbench_research_start as intake
from .contracts import ResearchError, canonical, fingerprint, identifier
from .research_project import require, safe_path, write_bytes_once
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


COMMAND = "research_supply"
SCHEMA = "local-workbench-research-supply-v1"
FIELDS = ("request_id", "adaptive_request_id", "evidence")


def _owner(con, parent_id):
    row = con.execute("SELECT value FROM metadata WHERE key=?", (COMMAND + ":" + parent_id,)).fetchone()
    return row[0] if row else None


def _batch_id(digest):
    return "research-supply-batch-" + digest[:32]


def _validate(record, request_id, digest):
    intent = record.get("intent", {})
    require(record.get("schema_version") == SCHEMA and record.get("status") in ("preparing", "incomplete", "completed")
            and intent.get("request_id") == request_id and intent.get("request_sha256") == digest
            and intent.get("batch_request_id") == _batch_id(digest)
            and type(intent.get("expected_source_sha256")) is str and re.fullmatch(r"[0-9a-f]{64}", intent["expected_source_sha256"])
            and record.get("record_sha256") == fingerprint({key: value for key, value in record.items() if key != "record_sha256"}),
            "EVIDENCE_CHANGED", "The original supplemental request or its continuation identity changed.")
    return intent


def _load(con, request_id):
    row = con.execute("SELECT digest,record FROM requests WHERE command=? AND id=?", (COMMAND, request_id)).fetchone()
    require(row is not None, "ARTIFACT_NOT_FOUND", "No saved supplemental original matches this request.")
    record = parse_json(row["record"].encode("utf-8"), maximum=intake.MAX_START_BYTES, code="EVIDENCE_CHANGED")
    _validate(record, request_id, row["digest"])
    return record


def _save(manager, con, record):
    record["record_sha256"] = fingerprint({key: value for key, value in record.items() if key != "record_sha256"})
    manager._save(con, record["intent"]["request_id"], record)


def _input_path(manager, digest):
    return safe_path(intake._input_folder(manager, digest) / "supply-request.json")


def _parent_inputs(parent):
    result = parent.get("result") or {}
    batch = result.get("batch") or {}
    grant = result.get("authorization") or {}
    scope = (batch.get("grant") or {}).get("knowledge_scope")
    expected = scope.get("source_sha256") if type(scope) is dict and scope.get("document_id") is None else None
    steps = batch.get("steps") or []
    require(parent["status"] == "completed" and parent["intent"].get("mode", "adaptive") == "adaptive"
            and result.get("status") == "waiting" and (batch.get("stop") or {}).get("code") == "MISSING_EVIDENCE"
            and type(expected) is str and re.fullmatch(r"[0-9a-f]{64}", expected)
            and steps and all(step["status"] == "completed" for step in steps)
            and len(steps) < grant["max_actions"] and registry.SOURCE in grant["effective_methods"]
            and grant["max_evidence_reads"] > 0,
            "SUPPLY_NOT_AVAILABLE", "The original adaptive grant must wait for a specific original with allowance left for its source action.")
    return result, expected


def _parent_for_record(parent_record, record):
    if record["intent"].get("kind") == "private_csv_roles":
        from . import workbench_private_roles
        return workbench_private_roles.parent_inputs(parent_record)
    if record["intent"].get("kind") == "private_observed_record":
        from . import workbench_observed_record_supply
        return workbench_observed_record_supply.parent_inputs(parent_record)
    if record["intent"].get("kind") == "private_passage_lines":
        from . import workbench_private_passage_supply
        return workbench_private_passage_supply.parent_inputs(parent_record)
    return _parent_inputs(parent_record)


def _bind_parent(con, intent, parent, expected):
    require(_owner(con, intent["adaptive_request_id"]) == intent["request_id"]
            and parent["project_id"] == intent["project_id"] and parent["batch_request_id"] == intent["adaptive_batch_request_id"]
            and parent["batch"]["snapshot_ref"] == intent["snapshot_ref_before"] and expected == intent["expected_source_sha256"],
            "EVIDENCE_CHANGED", "The supplemental request is no longer bound to the original study, stop and source.")


def _batch_body(body, intent, parent):
    grant = parent["batch"]["grant"]
    return {"request_id": intent["batch_request_id"], "project_id": intent["project_id"],
            "expected_state_version": intent["state_version_before"], "question": grant["question"],
            "mode": "adaptive", "max_actions": 1, "allowed_methods": [registry.SOURCE],
            "source_receipt_sha256s": [], "knowledge_scope": grant["knowledge_scope"], "evidence": body["evidence"]}


def _check_snapshot(project, state, parent):
    grant, budget = parent["authorization"], state["budget"]
    project._require_fresh(state, state, None)
    require(not any(row["status"] in {"prepared", "running", "unknown"} for row in state.get("controller_requests", []))
            and not any(budget.get(key, 0) for key in ("evidence_reads_reserved", "local_tool_calls_reserved", "model_requests_reserved", "fits_reserved")),
            "EXECUTION_UNKNOWN", "Inspect the pending operation before supplying the original.")
    require(state["snapshot_ref"] == parent["batch"]["snapshot_ref"], "STALE_STATE",
            "The project changed after its saved evidence stop.")
    require(budget["lineage_ref"] == grant["budget_ref"] and budget["local_tool_call_limit"] == grant["max_tool_calls"]
            and budget["evidence_read_limit"] == grant["max_evidence_reads"], "EVIDENCE_CHANGED",
            "The project's remaining allowance must use the original grant.")
    require(budget["evidence_reads_used"] < budget["evidence_read_limit"]
            and len(state.get("evidence_sources", [])) < budget["evidence_read_limit"],
            "BUDGET_EXHAUSTED", "The original allowance has no remaining source read or original slot.")
    task = state.get("evidence_task_ref") or {}
    child = parent["batch"]["steps"][-1]["parent"]["result"]["child"]
    require(task.get("method_id") == registry.SOURCE and task.get("based_on_action_id") == child["id"],
            "SUPPLY_NOT_AVAILABLE", "The committed result must have a bound source task.")


def _check_completed(manager, record):
    if record["intent"].get("kind") == "private_csv_roles":
        from . import workbench_private_roles
        return workbench_private_roles.check_completed(manager, record)
    if record["intent"].get("kind") in ("private_passage_lines", "private_observed_record"):
        from . import workbench_private_passage_supply
        return workbench_private_passage_supply.check_completed(manager, record)
    intent, result = record["intent"], record["result"]
    try:
        batch = manager._read_batch_record(intent["batch_request_id"], expect_recipe=True)
    except ResearchError as error:
        if error.code in ("ARTIFACT_NOT_FOUND", "PROJECT_NOT_FOUND"):
            raise ResearchError("EVIDENCE_CHANGED", "The original supplemental source action is unavailable.") from error
        raise
    require(batch["status"] == "completed" and batch["intent"]["request_sha256"] == intent["batch_body_sha256"]
            and batch["intent"]["snapshot_ref_before"] == intent["snapshot_ref_before"]
            and batch["body"]["knowledge_scope"]["source_sha256"] == intent["expected_source_sha256"]
            and batch["body"]["allowed_methods"] == [registry.SOURCE] and batch["body"]["max_actions"] == 1
            and result["command"] == COMMAND and result["request_id"] == intent["request_id"]
            and result["project_id"] == intent["project_id"] == batch["body"]["project_id"]
            and result["batch_request_id"] == intent["batch_request_id"]
            and result["adaptive_request_id"] == intent["adaptive_request_id"]
            and result["expected_source_sha256"] == intent["expected_source_sha256"]
            and result["status"] == batch["result"]["status"] and result["batch"] == batch["result"]["batch"],
            "EVIDENCE_CHANGED", "The saved supplemental receipt and its authorized source action differ.")


def submit(manager, body, digest, *, identity, writer_held=False):
    request_id = body["request_id"]
    try:
        parent_id = identifier(body["adaptive_request_id"], "adaptive_request_id")
        require(request_id != parent_id, "INVALID_REQUEST", "A supplemental original needs its own request ID.")
    except ResearchError as error:
        raise intake.PreflightRejected(error.code, str(error)) from error
    with nullcontext() if writer_held else manager._writer():
        with manager._connect() as con:
            old = manager._old(con, body, digest)
            if old is not None:
                parent, expected = _parent_inputs(intake.read_record(manager, parent_id))
                intent = _validate(old, request_id, digest)
                _bind_parent(con, intent, parent, expected)
                if old["status"] == "completed":
                    _check_completed(manager, old)
                    return manager._completed(old)
                require(intent["runtime"] == identity(), "CODE_CHANGED", "Resume using the original supplemental implementation.")
                child_body = _batch_body(body, intent, parent)
                require(intent["batch_body_sha256"] == fingerprint(child_body)
                        and _read_file(_input_path(manager, digest), intake.MAX_START_BYTES) == canonical(body).encode("utf-8"),
                        "EVIDENCE_CHANGED", "The original supplemental upload or its source action changed.")
                if con.execute("SELECT 1 FROM requests WHERE command='recipe_batch' AND id=?", (intent["batch_request_id"],)).fetchone() is None:
                    _, project = manager._project(con, intent["project_id"], active=True)
                    _check_snapshot(project, project.status(), parent)
                record = old
            else:
                try:
                    parent, expected = _parent_inputs(intake.read_record(manager, parent_id))
                    require(_owner(con, parent_id) is None, "SUPPLY_ALREADY_ACCEPTED",
                            "The waiting study already owns a completed or recoverable supplemental original.")
                    _, project = manager._project(con, parent["project_id"], active=True)
                    manager._no_pending_batch(con, parent["project_id"], evidence=True)
                    state = project.status()
                    _check_snapshot(project, state, parent)
                    evidence = body["evidence"]
                    require(type(evidence) is dict and type(evidence.get("sources")) is list and len(evidence["sources"]) == 1,
                            "INVALID_SOURCE_SELECTION", "Supply the one original file requested by this study.")
                    intent = {"request_id": request_id, "request_sha256": digest, "adaptive_request_id": parent_id,
                              "adaptive_batch_request_id": parent["batch_request_id"], "project_id": state["id"],
                              "batch_request_id": _batch_id(digest), "expected_source_sha256": expected,
                              "snapshot_ref_before": state["snapshot_ref"], "state_version_before": state["state_version"],
                              "runtime": identity()}
                    child_body = _batch_body(body, intent, parent)
                    manager._recipe_batch_inputs(child_body)
                    intake.reserve_batch(con, request_id, intent["batch_request_id"])
                except ResearchError as error:
                    raise intake.PreflightRejected(error.code, str(error)) from error
                intent["batch_body_sha256"] = fingerprint(child_body)
                path = _input_path(manager, digest)
                path.parent.mkdir(parents=True, exist_ok=True)
                write_bytes_once(path, canonical(body).encode("utf-8"))
                record = manager._accept(con, body, digest, COMMAND, intent)
                record["schema_version"] = SCHEMA
                _save(manager, con, record)
                con.execute("INSERT INTO metadata VALUES(?,?)", (COMMAND + ":" + parent_id, request_id))
        continued = manager._run_batch(child_body, recipe_run=True, start_request_id=request_id)
        batch = manager._read_batch_record(intent["batch_request_id"], expect_recipe=True)
        result = manager._response(COMMAND, request_id, intent["project_id"], status=continued["status"],
            adaptive_request_id=parent_id, expected_source_sha256=expected,
            batch_request_id=intent["batch_request_id"], batch=continued["batch"])
        record.update(status="completed" if batch["status"] == "completed" else "incomplete", result=result)
        with manager._connect() as con:
            from .workbench_research_delivery import enroll
            enroll(manager, con, record)
            _save(manager, con, record)
        return dict(result, replayed=old is not None)


def read_record(manager, request_id):
    identifier(request_id)
    with manager._connect(readonly=True) as con:
        record = _load(con, request_id)
        intent = record["intent"]
        parent, expected = _parent_for_record(intake.read_record(manager, intent["adaptive_request_id"]), record)
        _bind_parent(con, intent, parent, expected)
    if record["status"] == "completed":
        _check_completed(manager, record)
    return record


def original_body(manager, request_id):
    record = read_record(manager, request_id)
    intent = record["intent"]
    digest = intent["request_sha256"]
    raw = _read_file(_input_path(manager, digest), intake.MAX_START_BYTES)
    body = parse_json(raw, maximum=intake.MAX_START_BYTES, code="EVIDENCE_CHANGED")
    require(fingerprint(body) == digest and body.get("request_id") == request_id
            and body.get("adaptive_request_id") == intent["adaptive_request_id"],
            "EVIDENCE_CHANGED", "The original supplemental request changed.")
    return body


def add_link(manager, parent_record):
    parent_id = parent_record["intent"]["request_id"]
    with manager._connect(readonly=True) as con:
        request_id = _owner(con, parent_id)
        if request_id is None:
            return parent_record
        record = _load(con, request_id)
        parent, expected = _parent_for_record(parent_record, record)
        _bind_parent(con, record["intent"], parent, expected)
    field = {"private_csv_roles": "role_supply_request_id", "private_passage_lines": "passage_supply_request_id",
             "private_observed_record": "observed_supply_request_id"}.get(
        record["intent"].get("kind"), "supply_request_id")
    return {**parent_record, field: request_id}
