"""Continue an unresolved private passage using exact lines from the previously sealed original."""
from base64 import b64encode
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path

from . import method_registry as registry, project_private_oks as private
from . import workbench_observed_record_supply as observed, workbench_research_start as intake, workbench_research_supply as supply, workbench_research_library as library
from .contracts import ResearchError, canonical, fingerprint, identifier
from .research_project import require, write_bytes_once
from .source_evidence_adapter import _read_file


KIND = "private_passage_lines"
FIELDS = ("request_id", "adaptive_request_id", "source_sha256", "locator")
STOPS = {"PROJECT_PRIVATE_NO_MATCH", "PROJECT_PRIVATE_AMBIGUOUS"}


def identity(manager, kind):
    parts = {"runtime": manager.private_role_code_identity(), "passage": sha256(Path(__file__).read_bytes()).hexdigest()}
    if kind == observed.KIND:
        parts["observed"] = sha256(Path(observed.__file__).read_bytes()).hexdigest()
    return fingerprint(parts)


def parent_inputs(record):
    result = record.get("result") or {}
    batch, grant = result.get("batch") or {}, result.get("authorization") or {}
    saved = library.private_source(record["intent"]) or {}
    code = (saved.get("automatic_selection") or {}).get("code")
    steps = batch.get("steps") or []
    require(record["status"] == "completed" and record["intent"].get("mode", "adaptive") == "adaptive"
            and result.get("status") == "waiting" and code in STOPS and saved.get("status") == "waiting"
            and (batch.get("stop") or {}).get("code") == code and result.get("private_source") == saved
            and len(steps) < grant.get("max_actions", 0) and all(step["status"] == "completed" for step in steps)
            and registry.SOURCE in grant.get("effective_methods", [])
            and (batch.get("usage") or {}).get("evidence_reads", 0) < grant.get("max_evidence_reads", 0),
            "SUPPLY_NOT_AVAILABLE", "The original project must await an ambiguous or unmatched private passage with a source read and action left.")
    return result, saved["sha256"]


def saved_source(manager, record):
    saved = library.private_source(record["intent"])
    require(isinstance(saved, dict), "ARTIFACT_NOT_FOUND", "This study has no project-private text.")
    return private.verify_saved(intake._input_folder(manager, record["intent"]["request_sha256"]), saved)


def _selected(manager, parent_record, body):
    frozen = library.private_source(parent_record["intent"])
    require(frozen["sha256"] == body["source_sha256"], "EVIDENCE_CHANGED", "Select a passage from the original sealed source.")
    is_collection = frozen.get("schema_version") == private.collections.SCHEMA
    require(("document_sha256" in body) == is_collection, "INVALID_REQUEST", "Choose one exact document from the original collection.")
    if is_collection:
        digest = body["document_sha256"]
        document = next((row for row in frozen["documents"] if row["sha256"] == digest), None)
        require(document is not None, "EVIDENCE_CHANGED", "The selected document is outside the original project collection.")
        folder = intake._input_folder(manager, parent_record["intent"]["request_sha256"])
        raw = private.collections.original(folder, frozen, digest)
        filename = document["file_name"]
    else:
        raw, filename = saved_source(manager, parent_record), frozen["file_name"]
    attachment = private.parse_attachment({"file_name": filename, "bytes_base64": b64encode(raw).decode("ascii"),
                                           "locator": body["locator"]}, native_lines=True)
    if body["locator"]["kind"] == "pdf_page":
        from . import private_pdf_capture
        return private_pdf_capture.select_explicit(attachment)
    return attachment


def _batch(parent, intent, attachment, evidence):
    grant = parent["authorization"]
    observed_only = intent["kind"] == observed.KIND
    if evidence is None:
        source, selection = attachment.evidence()
        evidence = {"sources": [source], "selections": [selection], "remaining_questions": []}
    return {"request_id": intent["batch_request_id"], "project_id": intent["project_id"], "mode": "adaptive",
            "expected_state_version": intent["state_version_before"], "question": parent["batch"]["grant"]["question"],
            "max_actions": 1 if observed_only else grant["max_actions"] - len(parent["batch"]["steps"]),
            "allowed_methods": [registry.SOURCE] if observed_only else grant["effective_methods"], "evidence": evidence,
            "source_receipt_sha256s": [], "knowledge_scope": {"source_sha256": attachment.summary()["sha256"], "document_id": None}}


def _check_budget(project, state, parent):
    grant, budget = parent["authorization"], state["budget"]
    project._require_fresh(state, state, None)
    require(state["snapshot_ref"] == parent["batch"]["snapshot_ref"], "STALE_STATE", "The original project changed after its saved stop.")
    require(not any(budget.get(key, 0) for key in ("evidence_reads_reserved", "local_tool_calls_reserved", "model_requests_reserved", "fits_reserved"))
            and not any(row["status"] in {"prepared", "running", "unknown"} for row in state.get("controller_requests", [])),
            "EXECUTION_UNKNOWN", "An original project action is still pending.")
    require(budget["lineage_ref"] == grant["budget_ref"] and budget["local_tool_call_limit"] == grant["max_tool_calls"]
            and budget["evidence_read_limit"] == grant["max_evidence_reads"], "EVIDENCE_CHANGED", "The original allowance changed.")
    require(max(budget["evidence_reads_used"], len(state.get("evidence_sources", []))) < grant["max_evidence_reads"],
            "BUDGET_EXHAUSTED", "The original project has no remaining original read or source slot.")


def submit(manager, body, digest, *, writer_held=False):
    request_id, parent_id = identifier(body["request_id"]), identifier(body["adaptive_request_id"], "adaptive_request_id")
    kind = observed.KIND if "lookup_result_sha256" in body else KIND
    require(request_id != parent_id, "INVALID_REQUEST", "Use a distinct supplemental request ID.")
    with nullcontext() if writer_held else manager._writer():
        with manager._connect() as con:
            old = manager._old(con, body, digest)
            try:
                parent_record = intake.read_record(manager, parent_id)
                parent, expected = (observed.parent_inputs if kind == observed.KIND else parent_inputs)(parent_record)
                _, project = manager._project(con, parent["project_id"], active=True)
                require(private.is_private_project(con, parent["project_id"]), "EVIDENCE_CHANGED", "The original private project binding changed.")
                evidence, declaration = None, None
                if kind == observed.KIND:
                    attachment, evidence, declaration = observed.select(manager, parent, body, project)
                else:
                    attachment = _selected(manager, parent_record, body)
                chosen = attachment.summary()
                if old is None:
                    require(supply._owner(con, parent_id) is None, "SUPPLY_ALREADY_ACCEPTED", "The original study already has a supplement.")
                    manager._no_pending_batch(con, parent["project_id"], evidence=True)
                    state = project.status()
                    _check_budget(project, state, parent)
                    prior_ids = [step["parent"]["result"]["child"]["id"] for step in parent["batch"]["steps"]]
                    ids = [step["parent"]["result"]["child"]["id"] for step in parent["batch"]["steps"]
                           if registry.is_source(step["method_id"])]
                    intent = {"kind": kind, "request_id": request_id, "request_sha256": digest, "adaptive_request_id": parent_id,
                              "project_id": parent["project_id"], "expected_source_sha256": expected, "adaptive_batch_request_id": parent["batch_request_id"],
                              "batch_request_id": supply._batch_id(digest), "snapshot_ref_before": state["snapshot_ref"],
                              "state_version_before": state["state_version"], "runtime": identity(manager, kind), "private_passage": chosen,
                              "prior_source_action_ids": ids, "prior_action_ids": prior_ids}
                    if declaration:
                        intent["observed_declaration"] = declaration
                    child = _batch(parent, intent, attachment, evidence)
                    manager._recipe_batch_inputs(child)
                    intent["batch_body_sha256"] = fingerprint(child)
                    intake.reserve_batch(con, request_id, intent["batch_request_id"])
                    path = supply._input_path(manager, digest)
                    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    write_bytes_once(path, canonical(body).encode())
                    record = manager._accept(con, body, digest, supply.COMMAND, intent)
                    record["schema_version"] = supply.SCHEMA
                    supply._save(manager, con, record)
                    con.execute("INSERT INTO metadata VALUES(?,?)", (supply.COMMAND + ":" + parent_id, request_id))
                else:
                    record = old
                    intent = supply._validate(record, request_id, digest)
                    require(intent.get("kind") == kind and intent.get("observed_declaration") == declaration and intent["private_passage"] == chosen,
                            "EVIDENCE_CHANGED", "The original supplemental line range changed.")
                    supply._bind_parent(con, intent, parent, expected)
                    if old["status"] == "completed":
                        check_completed(manager, old)
                        return manager._completed(old)
                    child = _batch(parent, intent, attachment, evidence)
                    require(intent["runtime"] == identity(manager, kind), "CODE_CHANGED", "Resume with the original passage implementation.")
                    require(fingerprint(child) == intent["batch_body_sha256"]
                            and _read_file(supply._input_path(manager, digest), 8192) == canonical(body).encode(), "EVIDENCE_CHANGED", "The saved passage or grant changed.")
            except ResearchError as error:
                if old is None:
                    raise intake.PreflightRejected(error.code, str(error)) from error
                raise
        continued = manager._run_batch(child, recipe_run=True, start_request_id=request_id, **({"observed_parent_id": parent_id} if declaration else {"passage_parent_id": parent_id}))
        batch = manager._read_batch_record(intent["batch_request_id"], expect_recipe=True)
        result = manager._response(supply.COMMAND, request_id, intent["project_id"], kind=kind, status=continued["status"],
                                   adaptive_request_id=parent_id, expected_source_sha256=expected, private_passage=chosen,
                                   batch_request_id=intent["batch_request_id"], batch=continued["batch"],
                                   **({"lookup_result_sha256": declaration["lookup_result_sha256"]} if declaration else {}))
        record.update(status=batch["status"], result=result)
        with manager._connect() as con:
            from .workbench_research_delivery import enroll
            enroll(manager, con, record)
            supply._save(manager, con, record)
        return dict(result, replayed=old is not None)


def check_completed(manager, record):
    intent, result = record["intent"], record["result"]
    batch = manager._read_batch_record(intent["batch_request_id"], expect_recipe=True)
    body = batch["body"]
    require(batch["status"] == "completed" and batch["intent"]["request_sha256"] == intent["batch_body_sha256"]
            and batch["intent"]["snapshot_ref_before"] == intent["snapshot_ref_before"]
            and result["kind"] == intent["kind"] in (KIND, observed.KIND)
            and result.get("lookup_result_sha256") == intent.get("observed_declaration", {}).get("lookup_result_sha256") and result["request_id"] == intent["request_id"] and result["adaptive_request_id"] == intent["adaptive_request_id"]
            and result["project_id"] == body["project_id"] == intent["project_id"] and result["batch_request_id"] == intent["batch_request_id"]
            and result["private_passage"] == intent["private_passage"] and result["expected_source_sha256"] == intent["expected_source_sha256"]
            and body["knowledge_scope"]["source_sha256"] == intent["private_passage"]["sha256"] and result["batch"] == batch["result"]["batch"]
            and result["status"] == batch["result"]["status"], "EVIDENCE_CHANGED", "The saved line supplement differs from the original project batch.")
