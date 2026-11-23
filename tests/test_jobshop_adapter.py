"""Guard source validation and the zero-solve path for Job Shop."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from autoresearch import jobshop_adapter
from autoresearch.contracts import ResearchError, canonical


def source():
    return {"schema_version": "jobshop-availability-input-v1", "instance": "paired-example",
            "origin": {"url": "https://example.org/jobshop", "archive_sha256": "a" * 64},
            "jobs": [[[0, 2], [1, 1]], [[1, 1], [0, 2]]], "initial_starts": [[0, 2], [0, 2]],
            "machine_ready": {}}


def packet(document):
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / "input.json"
        path.write_text(canonical(document), encoding="utf-8")
        return jobshop_adapter.capture_source(path)


class JobShopAdapterTests(unittest.TestCase):
    def test_unchanged_schedule_does_not_load_solver(self):
        captured = jobshop_adapter.load_source(canonical(packet(source())).encode())
        with patch.object(jobshop_adapter, "_solve", side_effect=AssertionError("keep called the solver")):
            result = jobshop_adapter.execute(captured)["result"]
        self.assertEqual((result["action"], result["makespan"], result["solver_calls"]), ("keep", 4, 0))

    def test_saved_start_overlap_is_rejected_at_capture(self):
        document = source()
        document["initial_starts"][1][1] = 1
        with self.assertRaises(ResearchError) as exc:
            packet(document)
        self.assertEqual(exc.exception.code, "INVALID_SCHEDULE")

    def test_changed_availability_with_original_snapshot_is_rejected(self):
        saved = packet(source())
        changed = json.loads(canonical(saved))
        changed["input"]["machine_ready"]["1"] = 2
        with self.assertRaises(ResearchError) as exc:
            jobshop_adapter.load_source(canonical(changed).encode())
        self.assertEqual(exc.exception.code, "EVIDENCE_CHANGED")

    def test_observation_must_match_latest_result_and_its_evidence_task(self):
        schedule = {"id": "schedule-2", "result_sha256": "2" * 64, "status": "completed",
                    "command": jobshop_adapter.FOLLOWUP_TOOL_ID,
                    "observations": [{"kind": "machine_availability", "values": {"machines": [0, 1]}}]}
        doc = {"schema_version": "jobshop-machine-observation-v1", "schedule_action_id": "schedule-2",
               "schedule_result_sha256": schedule["result_sha256"], "machine_available_at": {"1": 3}}
        obs = {"kind": "source_observed", "selection_id": jobshop_adapter.OBSERVATION_SELECTION,
               "exact_text": canonical(doc)}
        evidence = {"id": "source-1", "result_sha256": "3" * 64, "status": "completed",
                    "method_instance": {"task_ref": {"based_on_action_id": "schedule-1"}},
                    "observations": [obs]}
        project = {"actions": [schedule], "evidence_actions": [evidence]}
        self.assertEqual(jobshop_adapter.latest_binding(project), {})
        evidence["method_instance"]["task_ref"]["based_on_action_id"] = schedule["id"]
        self.assertEqual(jobshop_adapter.latest_binding(project)["availability_action_id"], "source-1")
        obs["exact_text"] = canonical({**doc, "schedule_result_sha256": "1" * 64})
        self.assertEqual(jobshop_adapter.latest_binding(project), {})


if __name__ == "__main__":
    unittest.main()
