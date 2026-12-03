"""Record the fixed table workflow even for an original-heading-only question."""

import unittest
from unittest.mock import patch

from autoresearch import method_registry as registry, workbench_study_plan as study


class FixedStudyPlanTests(unittest.TestCase):
    def test_fixed_baseline_keeps_the_predefined_group_action_in_its_plan_and_outcome(self):
        question = "Is § 19.01 marked Reserved in the 2025 GovInfo CFR Title 17 Volume 1 XML?"
        original = {"archive_url": "https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml",
                    "section": "19.01", "quote": "# § 19.01 [Reserved]", "source_sha256": "a" * 64,
                    "locator": {"kind": "text_lines", "value": "1"}}
        audit = {"command": study.tabular.TOOL_ID, "status": "completed", "id": "audit",
                 "observations": [{"kind": "tabular_quality_audit", "profile": {"rows": 3, "numeric_columns": []}}]}
        grouped = {"command": study.grouped.TOOL_ID, "status": "completed", "id": "grouped",
                   "observations": [{"summary": {"numeric_columns": []}}]}
        source = {"id": "read", "status": "completed", "receipt_snapshot_sha256": "receipt",
                  "observations": [{"kind": "source_observed", "exact_text": original["quote"],
                                    "evidence_refs": [{"source_sha256": original["source_sha256"], "locator": original["locator"]}]}]}
        state = {"actions": [audit], "evidence_actions": [source], "source_snapshot_sha256": "b" * 64}
        body = {"question": question, "evidence": None, "knowledge_scope": None, "source_receipt_sha256s": []}

        with patch.object(study.registry, "primary_id", return_value=study.tabular.TOOL_ID), \
                patch.object(study.project_design, "current", return_value=None):
            fixed_body = {**body, "mode": "fixed"}
            adaptive_body = {**body, "mode": "adaptive"}
            fixed = study.create(fixed_body, state, {"source": original})
            adaptive = study.create(adaptive_body, state, {"source": original})

        def finished(ids):
            return [{"status": "completed", "parent": {"result": {"child": {"id": action_id}}}} for action_id in ids]

        fixed_record = {"body": fixed_body, "research_plan": fixed, "steps": finished(["audit", "grouped", "read"])}
        adaptive_record = {"body": adaptive_body, "research_plan": adaptive, "steps": finished(["audit", "read"])}
        receipts = {"receipt"}
        self.assertFalse(fixed["group_requested"])
        self.assertEqual(fixed["checks"], [study.tabular.TOOL_ID, study.grouped.TOOL_ID, registry.SOURCE])
        self.assertEqual(adaptive["checks"], [study.tabular.TOOL_ID, registry.SOURCE])
        self.assertIsNone(study.assessment(state, fixed_record, receipts))
        comparison = study.assessment({**state, "actions": [audit, grouped]}, fixed_record, receipts)
        result = study.assessment(state, adaptive_record, receipts)
        self.assertEqual(result["findings"]["heading"], comparison["findings"]["heading"])
        self.assertEqual(comparison["action_ids"], ["audit", "grouped", "read"])
        self.assertEqual(result["action_ids"], ["audit", "read"])
