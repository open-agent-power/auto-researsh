"""Resume an explicitly authorized active study only across a provable local execution boundary."""
from hashlib import sha256
from pathlib import Path
import json
import threading

from . import workbench_research_delivery as delivery, workbench_research_start as start, workbench_research_supply as supply
from . import workbench_private_roles as roles, workbench_private_passage_supply as passages
from .contracts import ResearchError
from .research_project import require
from .tabular_quality_adapter import _parse


def code_identity():
    return sha256(Path(__file__).read_bytes()).hexdigest()


def _candidate(manager, con, active):
    selected = []
    for row in con.execute("SELECT id,command,record FROM requests WHERE command IN (?,?) "
                           "AND json_extract(record,'$.intent.project_id')=? ORDER BY rowid DESC",
                           (start.COMMAND, supply.COMMAND, active)):
        # Read only records belonging to the selected project, under its existing manager writer.
        saved = _parse(row["record"].encode())
        intent = saved["intent"]
        parent_id = intent.get("adaptive_request_id") if row["command"] == supply.COMMAND else row["id"]
        parent, root = start._load(con, parent_id)
        if root.get("mode", "adaptive") != "adaptive" or root["authorization"].get("resume_on_restart") is not True:
            continue
        pending = saved["status"] in ("preparing", "incomplete")
        report = saved.get("delivery") or {}
        if pending or (saved["status"] == "completed" and report.get("resumable")):
            selected.append((row["command"], row["id"], root, pending))
    if len(selected) > 1:
        # An earlier report may be stale after a later explicitly accepted supplement.
        pending = [item for item in selected if item[3]]
        if len(pending) == 1:
            selected = pending
    require(len(selected) <= 1, "AMBIGUOUS_RESTART", "Several eligible native operations require review.")
    return selected[0] if selected else None


def _boundary(manager, project, saved, state, *, for_report=False):
    budget = state["budget"]
    require(not any(budget.get(key, 0) for key in ("fits_reserved", "model_requests_reserved", "local_tool_calls_reserved", "evidence_reads_reserved"))
            and not any(row["status"] in ("prepared", "pending", "running", "unknown", "sending")
                        for key in ("actions", "evidence_actions", "controller_requests", "source_requests")
                        for row in state.get(key, [])), "EXECUTION_UNKNOWN", "The original execution needs reconciliation.")
    from .host_model_selection import HostModelSelection, PENDING
    require(not any(row["status"] in PENDING for row in HostModelSelection(project.root).status()["requests"]),
            "EXECUTION_UNKNOWN", "A model request is unresolved.")
    batch = manager._read_batch_record(saved["intent"]["batch_request_id"], expect_recipe=True)
    require(batch["body"]["project_id"] == state["id"] and batch["intent"]["source_snapshot_sha256"] == state["source_snapshot_sha256"],
            "EVIDENCE_CHANGED", "The saved native continuation and source identity differ.")
    settled = 0
    for step in batch["steps"]:
        parent, child = manager._batch_core_step(project, state, batch, step)
        if parent is None and child is None:
            require(step is batch["steps"][-1] and step["snapshot_ref_before"] == state["snapshot_ref"],
                    "STALE_STATE", "An undispatched candidate differs from the current project.")
        elif for_report and parent is not None and parent["status"] in ("rejected", "failed"):
            require(child is None or child["status"] == "failed", "EXECUTION_UNKNOWN", "The terminal research action is ambiguous.")
        else:
            require(parent is not None and parent["status"] == "completed" and child is not None and child["status"] == "completed",
                    "EXECUTION_UNKNOWN", "An action lacks its committed controller and child result.")
            settled += 1
    require(settled > 0, "NO_COMMITTED_BOUNDARY", "There is no committed child action in this batch.")
    return batch


def recover(manager):
    """Perform a single startup scan. The original budgets, worker and dispatcher own all later actions."""
    try:
        with manager._connect(readonly=True) as con:
            active = manager._active(con)
            if active is None or _candidate(manager, con, active) is None:
                return {"status": "idle"}
        with manager._writer():
            with manager._connect(readonly=True) as con:
                require(manager._active(con) == active, "STALE_STATE", "Selection changed during the startup scan.")
                choice = _candidate(manager, con, active)
                if choice is None:
                    return {"status": "idle"}
                command, request_id, root, pending = choice
                _, project = manager._project(con, active, active=True)
            module = start if command == start.COMMAND else supply
            saved = module.read_record(manager, request_id)
            state = project.status()
            require(root.get("restart_protocol_sha256") == code_identity() and root["runtime"] == manager.restart_intake_identity(), "CODE_CHANGED", "The original native runtime changed.")
            _boundary(manager, project, saved, state, for_report=not pending)
            if not pending:
                require(saved["delivery"]["snapshot_ref"] == state["snapshot_ref"], "STALE_STATE", "The pending report is stale.")
                result = saved["result"]
            elif command == start.COMMAND:
                result = manager._start_research(start.original_body(manager, saved), library=root.get("library"), writer_held=True)
            else:
                original = supply.original_body(manager, request_id)
                digest = saved["intent"]["request_sha256"]
                if saved["intent"].get("kind") == roles.KIND:
                    result = roles.submit(manager, original, digest, writer_held=True)
                elif saved["intent"].get("kind") in (passages.KIND, passages.observed.KIND):
                    result = passages.submit(manager, original, digest, writer_held=True)
                else:
                    result = supply.submit(manager, original, digest, identity=manager.restart_supply_identity, writer_held=True)
        # The exporter verifies its frozen parent, snapshot and selected project under its own writer.
        result = delivery.finish(manager, result)
        return {"status": "resumed", "stop": (result.get("batch") or {}).get("stop", {}).get("code"),
                "report": (result.get("delivery") or {}).get("status")}
    except ResearchError as error:
        return {"status": "held", "code": error.code}


def start_worker(manager):
    def task():
        try:
            result = recover(manager)
        except Exception:
            result = {"status": "held", "code": "RESTART_RECOVERY_FAILED"}
        if result.get("status") != "idle":
            print(json.dumps({"event": "workbench_restart_recovery", **result}), flush=True)

    worker = threading.Thread(target=task, name="workbench-restart-recovery", daemon=True)
    worker.start()
    return worker
