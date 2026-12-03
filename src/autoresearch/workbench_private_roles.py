"""Append project-private role declarations without replacing the original intake or its allowance."""
from contextlib import nullcontext
from . import method_registry as registry, project_design, project_private_oks, workbench_prediction_experiment as experiment
from . import workbench_recipe_batch as recipe_batch, project_private_csv_oks as csv_oks
from . import workbench_research_start as intake, workbench_research_supply as supply
from .contracts import canonical, fingerprint, identifier
from .research_project import require, write_bytes_once


KIND = "private_csv_roles"
FIELDS = ("request_id", "adaptive_request_id", "source_sha256", "roles")


def parent_inputs(record):
    parent = record.get("result") or {}
    batch = parent.get("batch") or {}
    private = (parent.get("selection") or {}).get("project_private_csv")
    grant = parent.get("authorization") or {}
    require(record["status"] == "completed" and record["intent"].get("mode", "adaptive") == "adaptive"
            and parent.get("status") == "waiting" and batch["stop"]["code"] == "PRIVATE_CSV_INPUT_REQUIRED"
            and private and private["missing_evidence"] and 0 < len(batch["steps"]) < grant["max_actions"]
            and all(step["status"] == "completed" for step in batch["steps"])
            and grant.get("max_fit_attempts", 0) > 0 and experiment.METHODS["random_cv"] in grant["effective_methods"],
            "SUPPLY_NOT_AVAILABLE", "The original private study must be waiting for column roles with unused actions and fitting authorization.")
    return parent, private["sha256"]


def _batch(intent, parent, inline_evidence):
    grant = parent["authorization"]
    return {"request_id": intent["batch_request_id"], "project_id": parent["project_id"], "mode": "adaptive",
            "expected_state_version": intent["state_version_before"] + 1, "question": parent["batch"]["grant"]["question"],
            "max_actions": grant["max_actions"] - len(parent["batch"]["steps"]),
            "allowed_methods": [method for method in grant["effective_methods"] if method in {*experiment.METHODS.values(), registry.SOURCE}],
            "evidence": inline_evidence if not intent["source_receipt_sha256s"] else None, "source_receipt_sha256s": intent["source_receipt_sha256s"],
            "knowledge_scope": parent["batch"]["grant"]["knowledge_scope"]}


def _remaining_grant(parent):
    grant = parent["authorization"]
    batch = parent["batch"]
    budget = batch["budget"]
    return {**grant, "max_actions": grant["max_actions"] - len(batch["steps"]),
            "max_tool_calls": grant["max_tool_calls"] - budget["local_tool_calls_used"],
            "max_fit_attempts": grant["max_fit_attempts"] - budget["fit_attempts_used"]}


def _check_bound(state, event, digest, design):
    bound = project_design.current(state)
    return bool(bound and bound["request_id"] == "research-start-design-" + digest[:32] and bound.get("private_csv_roles") == event
                and bound["resource"] == design["resource"] and bound["training"] == design["training"])


def submit(manager, body, digest, *, launcher=None, writer_held=False):
    request_id = identifier(body["request_id"])
    parent_id = identifier(body["adaptive_request_id"], "adaptive_request_id")
    require(request_id != parent_id, "INVALID_REQUEST", "A role clarification needs a distinct request ID.")
    with nullcontext() if writer_held else manager._writer():
        with manager._connect() as con:
            parent_record = intake.read_record(manager, parent_id)
            parent, source_sha = parent_inputs(parent_record)
            original_body = intake.original_body(manager, parent_record)
            original_evidence = intake.batch_body(original_body, parent_record["intent"])["evidence"]
            old = manager._old(con, body, digest)
            _, project = manager._project(con, parent["project_id"], active=True)
            require(project_private_oks.is_private_project(con, parent["project_id"])
                    and body["source_sha256"] == source_sha, "EVIDENCE_CHANGED", "Bind the original private CSV digest.")
            if old is not None:
                intent = supply._validate(old, request_id, digest)
                require(intent.get("kind") == KIND, "IDEMPOTENCY_CONFLICT", "Use the original role clarification request.")
                supply._bind_parent(con, intent, parent, source_sha)
                if old["status"] == "completed":
                    check_completed(manager, old)
                    return manager._completed(old)
            state = project.status()
            roles = body["roles"]
            require(type(roles) is dict and set(roles) == {"target", "features", "groups"}, "INVALID_PRIVATE_CSV_ROLES",
                    "Supply the target, predictor list and optional group list, using original column names.")
            event = {**roles, "source_sha256": source_sha}
            packet = project._source(state)
            require(packet["source"]["sha256"] == source_sha, "EVIDENCE_CHANGED", "The project's original table differs.")
            # Validate all roles before the intent can claim the single continuation slot.
            from . import tabular_quality_adapter as tabular
            spec, _, (header, _, _) = tabular._checked(packet)
            project_design.effective_private_roles(packet, spec, header, event)
            profile = {**parent["selection"]["project_private_csv"], "roles": roles, "missing_evidence": []}
            grant = parent["authorization"]
            question = parent["batch"]["grant"]["question"]
            remaining = _remaining_grant(parent)
            design = experiment.plan(question, grant, packet, private_roles=roles, role_event=event)
            require(design is not None, "SUPPLY_NOT_AVAILABLE", "The original question and grant do not permit fitting this design.")
            budget = state["budget"]
            require(budget["lineage_ref"] == grant["budget_ref"] and budget["local_tool_call_limit"] == grant["max_tool_calls"]
                    and budget["evidence_read_limit"] == grant["max_evidence_reads"] and budget["fit_limit"] <= grant["max_fit_attempts"],
                    "EVIDENCE_CHANGED", "The project and original grant budgets differ.")
            if old is None:
                require(supply._owner(con, parent_id) is None, "SUPPLY_ALREADY_ACCEPTED", "This study already has a role or evidence supplement.")
                manager._no_pending_batch(con, parent["project_id"], evidence=True)
                project._require_fresh(state, state, None)
                require(state["snapshot_ref"] == parent["batch"]["snapshot_ref"] and not project_design.current(state),
                        "STALE_STATE", "The project changed after the saved role request.")
                require(budget["local_tool_calls_used"] < grant["max_tool_calls"]
                        and grant["max_fit_attempts"] - budget["fit_attempts_used"] >= 10,
                        "BUDGET_EXHAUSTED", "The original unused allowance must cover the five-fold protocol.")
                original_batch = manager._read_batch_record(parent["batch_request_id"], expect_recipe=True)
                receipts = sorted(recipe_batch.allowed_sources(original_batch))
                intent = {"kind": KIND, "source_receipt_sha256s": receipts, "request_id": request_id, "request_sha256": digest, "adaptive_request_id": parent_id,
                          "project_id": state["id"], "expected_source_sha256": source_sha, "adaptive_batch_request_id": parent["batch_request_id"],
                          "batch_request_id": supply._batch_id(digest), "snapshot_ref_before": state["snapshot_ref"],
                          "state_version_before": state["state_version"], "runtime": manager.private_role_code_identity(),
                          "role_event": event}
                intent["batch_body_sha256"] = fingerprint(_batch(intent, parent, original_evidence))
                require(launcher is not None or not csv_oks.is_candidate_receipt(parent.get("private_csv_oks")),
                        "PROJECT_PRIVATE_OKS_DISABLED", "Restore the original local OKS setup before submitting new role evidence.")
                capture = csv_oks.prepare_candidates(launcher, profile, question, remaining, design, audit_completed=True)
                if csv_oks.is_candidate_receipt(capture.receipt):
                    decision = capture.receipt["selection"]
                    require(decision["selected"] == experiment.DESIGN, "PRIVATE_CSV_RECIPE_REQUIRED",
                            " ".join(decision["missing_evidence"]))
                intake.reserve_batch(con, request_id, intent["batch_request_id"])
                path = supply._input_path(manager, digest)
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                csv_oks.persist(path.parent, capture, profile, experiment.DESIGN, question=question, grant=remaining, audit_completed=True)
                intent["private_csv_oks"] = capture.receipt
                write_bytes_once(path, canonical(body).encode())
                record = manager._accept(con, body, digest, supply.COMMAND, intent)
                record["schema_version"] = supply.SCHEMA
                supply._save(manager, con, record)
                con.execute("INSERT INTO metadata VALUES(?,?)", (supply.COMMAND + ":" + parent_id, request_id))
            else:
                record = old
                csv_oks.verify_saved(supply._input_path(manager, digest).parent, intent["private_csv_oks"], profile, experiment.DESIGN,
                                     question=question, grant=remaining, audit_completed=True)
                require(intent["role_event"] == event and intent["runtime"] == manager.private_role_code_identity(),
                        "CODE_CHANGED", "Use the role declaration's original runtime and request.")
        if not _check_bound(state, event, digest, design):
            require(state["snapshot_ref"] == intent["snapshot_ref_before"], "STALE_STATE", "The source project changed before role binding.")
            experiment.bind(project, design, digest, role_event=event, expected_version=intent["state_version_before"])
        child = _batch(intent, parent, original_evidence)
        require(fingerprint(child) == intent["batch_body_sha256"], "EVIDENCE_CHANGED", "The remaining action allowance changed.")
        continued = manager._run_batch(child, recipe_run=True, start_request_id=request_id, role_parent_id=parent_id)
        batch = manager._read_batch_record(intent["batch_request_id"], expect_recipe=True)
        result = manager._response(supply.COMMAND, request_id, intent["project_id"], kind=KIND,
            status=continued["status"], roles=roles, private_csv_oks=intent["private_csv_oks"], adaptive_request_id=parent_id, expected_source_sha256=source_sha,
            batch_request_id=intent["batch_request_id"], batch=continued["batch"])
        record.update(status=batch["status"], result=result)
        with manager._connect() as con:
            from .workbench_research_delivery import enroll
            enroll(manager, con, record)
            supply._save(manager, con, record)
        return dict(result, replayed=old is not None)


def check_completed(manager, record):
    intent, result = record["intent"], record["result"]
    parent, _ = parent_inputs(intake.read_record(manager, intent["adaptive_request_id"]))
    profile = {**parent["selection"]["project_private_csv"], "roles": result["roles"], "missing_evidence": []}
    csv_oks.verify_saved(supply._input_path(manager, intent["request_sha256"]).parent, intent["private_csv_oks"], profile, experiment.DESIGN,
                         question=parent["batch"]["grant"]["question"], grant=_remaining_grant(parent), audit_completed=True)
    saved = manager._read_batch_record(intent["batch_request_id"], expect_recipe=True)
    require(saved["status"] == "completed" and saved["intent"]["request_sha256"] == intent["batch_body_sha256"]
            and saved["body"]["project_id"] == intent["project_id"] == result["project_id"]
            and result["private_csv_oks"] == intent["private_csv_oks"]
            and result["roles"] == {key: intent["role_event"][key] for key in ("target", "features", "groups")}
            and result["kind"] == KIND and result["expected_source_sha256"] == intent["expected_source_sha256"]
            and result["batch_request_id"] == intent["batch_request_id"] and saved["result"]["batch"] == result["batch"],
            "EVIDENCE_CHANGED", "The saved role continuation and its project batch differ.")
