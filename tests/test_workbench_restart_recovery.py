"""A restarted service must reuse the active study, exact grant and committed children."""
import base64
import hashlib
import multiprocessing
import os
from pathlib import Path
import signal
import tempfile
import unittest
from unittest.mock import patch

from autoresearch import method_registry as registry, workbench_restart_recovery as recovery
from autoresearch.local_workbench import LocalWorkbench
import test_local_workbench_http as fixtures


def interrupt_service(root, body, boundary):
    """Terminate between actual durable writes, without a production fault-injection hook."""
    manager = LocalWorkbench(root)
    original_save = LocalWorkbench._save_batch

    def kill_after_second_save(instance, record):
        original_save(instance, record)
        if len(record["steps"]) == 2 and all(s["status"] == "completed" for s in record["steps"]):
            os.kill(os.getpid(), signal.SIGKILL)

    def kill_during_estimation(payload, parameters, fit_observer):
        fit_observer({"index": 1, "fold": 1, "estimator": "scaler", "status": "started"})
        os.kill(os.getpid(), signal.SIGKILL)

    if boundary == "unknown":
        injection = patch.object(registry.RIDGE["data.ridge-random-validation"], "execute", side_effect=kill_during_estimation)
    elif boundary == "report":
        injection = patch.object(manager, "_export", side_effect=lambda *args, **kwargs: os.kill(os.getpid(), signal.SIGKILL))
    else:
        injection = patch.object(LocalWorkbench, "_save_batch", kill_after_second_save)
    with injection:
        manager.start_research(body)


@unittest.skipUnless(os.name == "posix", "The interruption test uses SIGKILL")
class WorkbenchRestartRecoveryTests(unittest.TestCase):
    serve = fixtures.LocalWorkbenchHTTPTests.serve
    request = fixtures.LocalWorkbenchHTTPTests.request

    def crash(self, boundary, *, opt_in=True, max_actions=4):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "workbench"
        raw = ("weight,mpg\n" + "\n".join(f"{n},{2 * n + 1}" for n in range(40)) + "\n").encode()
        grant = {"max_actions": max_actions, "max_tool_calls": 4, "max_fit_attempts": 10, "max_evidence_reads": 0,
                 "allowed_methods": ["data.tabular-quality-audit", "data.ridge-random-validation", "data.prediction-negative-control"],
                 "budget_ref": "local:restart-boundary"}
        if opt_in:
            grant["resume_on_restart"] = True
        body = {"request_id": "restart-boundary", "question": "Using weight to predict mpg, cross-validate a model.",
                "source": {"encoding": "project-private-csv-v1", "file_name": "measurements.csv",
                           "bytes_base64": base64.b64encode(raw).decode(), "sha256": hashlib.sha256(raw).hexdigest()},
                "authorization": grant, "knowledge_scope": None, "evidence": None}
        child = multiprocessing.get_context("spawn").Process(target=interrupt_service, args=(root, body, boundary))
        child.start()
        try:
            child.join(45)
            self.assertEqual(child.exitcode, -signal.SIGKILL)
        finally:
            if child.is_alive():
                child.terminate()
                child.join(10)
            child.close()
        manager = LocalWorkbench(root)
        project, _ = manager.binding()
        return manager, project, project.status()

    def restart(self, manager):
        server = self.serve(local_workspace=manager, allow_local_actions=True)
        server.restart_worker.join(45)
        self.assertFalse(server.restart_worker.is_alive())
        status, receipt = self.request(server, "/api/local-workbench/research-start/restart-boundary.json")
        self.assertEqual(status, 200)
        return receipt

    def test_second_committed_action_is_followed_by_control_and_report_without_post(self):
        manager, project, before = self.crash("two")
        receipt = self.restart(manager)
        after = project.status()
        self.assertEqual((receipt["status"], receipt["result"]["delivery"]["status"]), ("completed", "available"))
        self.assertEqual([a["id"] for a in after["actions"][:2]], [a["id"] for a in before["actions"]])
        self.assertEqual((len(before["actions"]), len(after["actions"])), (2, 3))
        self.assertEqual((before["budget"]["fit_attempts_used"], after["budget"]["fit_attempts_used"]), (10, 10))
        self.assertEqual(recovery.recover(manager), {"status": "idle"})

    def test_pending_report_and_action_limit_resume_without_more_research(self):
        for boundary, cap in (("report", 4), ("two", 2)):
            with self.subTest(boundary=boundary):
                manager, project, before = self.crash(boundary, max_actions=cap)
                receipt = self.restart(manager)
                self.assertEqual((receipt["status"], receipt["result"]["delivery"]["status"]), ("completed", "available"))
                self.assertEqual(project.status(), before)
                if cap == 2:
                    self.assertEqual(receipt["result"]["batch"]["stop"]["code"], "ACTION_LIMIT")

    def test_inflight_fit_and_ungranted_history_are_left_with_original_state(self):
        for boundary, opt_in in (("unknown", True), ("two", False)):
            with self.subTest(boundary=boundary):
                manager, project, before = self.crash(boundary, opt_in=opt_in)
                receipt = self.restart(manager)
                self.assertEqual(receipt["status"], "incomplete")
                self.assertEqual(project.status(), before)
                if boundary == "unknown":
                    self.assertEqual((before["budget"]["fit_attempts_used"], before["budget"]["fits_reserved"]), (1, 9))
                    self.assertEqual(recovery.recover(manager)["code"], "EXECUTION_UNKNOWN")
                else:
                    self.assertEqual(recovery.recover(manager), {"status": "idle"})
