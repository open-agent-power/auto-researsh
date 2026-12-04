"""L0 cross-file contract hash & identity integrity tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autoresearch.evals.sandbox_judge import HandoffVerificationError, verify_run_handoff
from conftest import GOOD_PATCH, make_fixture_run

pytestmark = pytest.mark.swe_engine


def test_rejects_tampered_resolved_recipe_bytes(tmp_path: Path) -> None:
    run_dir, _ = make_fixture_run(tmp_path, "run-tamper-recipe", patch_content=GOOD_PATCH)
    resolved_path = run_dir / "resolved_recipe.json"
    data = json.loads(resolved_path.read_text(encoding="utf-8"))
    data["guardrails"]["max_total_steps"] = 999
    resolved_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    with pytest.raises(HandoffVerificationError, match="resolved_recipe_sha256"):
        verify_run_handoff(run_dir)


def test_rejects_tampered_patch_hash(tmp_path: Path) -> None:
    run_dir, _ = make_fixture_run(tmp_path, "run-tamper-patch", patch_content=GOOD_PATCH)
    (run_dir / "solution.patch").write_text(GOOD_PATCH + "\n# tampered\n", encoding="utf-8")

    with pytest.raises(HandoffVerificationError, match="solution.patch SHA-256 mismatch"):
        verify_run_handoff(run_dir)


def test_rejects_lineage_receipt_recipe_hash_mismatch(tmp_path: Path) -> None:
    run_dir, _ = make_fixture_run(tmp_path, "run-bad-receipt", patch_content=GOOD_PATCH)
    receipt = {
        "schema_version": "auto-research.lineage-receipt/v0.4",
        "run_id": "run-bad-receipt",
        "idempotency_key": "idem-1",
        "repo_commit_sha": "a" * 40,
        "recipe_content_sha256": "f" * 64,
        "oks_snapshot_ref": "git:" + "b" * 40,
        "model_snapshot_id": "test-model-snapshot",
        "isolation_mode": "subprocess_worktree",
        "docker_image_digest": None,
    }
    (run_dir / "lineage_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(HandoffVerificationError, match="recipe_content_sha256 mismatch"):
        verify_run_handoff(run_dir)


def test_rejects_run_id_directory_mismatch(tmp_path: Path) -> None:
    run_dir, _ = make_fixture_run(tmp_path, "run-id-mismatch", patch_content=GOOD_PATCH)
    task_path = run_dir / "task_input.json"
    task = json.loads(task_path.read_text(encoding="utf-8"))
    task["run_id"] = "different-run-id"
    task_path.write_text(json.dumps(task, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(HandoffVerificationError, match="must match the run directory name"):
        verify_run_handoff(run_dir)
