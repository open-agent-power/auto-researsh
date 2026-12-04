"""Unit tests for M4.1 evals.pack_loader (catalog, Group Split, governance)."""

from pathlib import Path

import pytest

from autoresearch.evals.pack_loader import (
    filter_tasks,
    get_task,
    load_catalog,
    load_governance,
)

pytestmark = pytest.mark.swe_engine

ROOT = Path(__file__).resolve().parents[2]
VALID_SHA = "9c5c8676c4a16238af48c494cf66a6a4e4fc5286"


def test_load_real_catalog_and_governance() -> None:
    tasks = load_catalog(ROOT / "eval_packs" / "catalog.yaml")
    assert len(tasks) >= 1
    first = get_task(ROOT / "eval_packs" / "catalog.yaml", "more_itertools_exactly_n_negative")
    assert first.split == "smoke"
    assert first.group_id == "more_itertools"
    assert first.base_commit == VALID_SHA
    assert first.public_test_cmd == ("python", "-m", "unittest", "discover", "-s", "tests", "-q")

    smoke_tasks = filter_tasks(ROOT / "eval_packs" / "catalog.yaml", split="smoke")
    assert [t.task_id for t in smoke_tasks] == ["more_itertools_exactly_n_negative"]

    policy, digest = load_governance(ROOT / "eval_packs" / "governance.yaml")
    assert policy["zero_regression_min"] == 1.0
    assert policy["max_infra_error_rate"] == 0.05
    assert policy["min_independent_tasks_for_keep"] == 15
    assert policy["max_cost_usd_regression_ratio"] == 0.25
    assert len(digest) == 64


def test_rejects_group_split_leakage_across_dev_and_validation(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.yaml"
    catalog.write_text(
        f"""
tasks:
  - task_id: repo_a_bug_1
    domain: software-engineering
    language: python
    split: dev
    group_id: repo_a
    base_commit: {VALID_SHA}
    public_test_cmd: pytest -q
  - task_id: repo_a_bug_2
    domain: software-engineering
    language: python
    split: validation
    group_id: repo_a
    base_commit: {VALID_SHA}
    public_test_cmd: pytest -q
""".strip()
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Group Split leakage"):
        load_catalog(catalog)


def test_rejects_duplicate_task_id_and_bad_commit(tmp_path: Path) -> None:
    dup_catalog = tmp_path / "dup.yaml"
    dup_catalog.write_text(
        f"""
tasks:
  - task_id: same_id
    domain: software-engineering
    language: python
    split: dev
    group_id: g1
    base_commit: {VALID_SHA}
    public_test_cmd: pytest -q
  - task_id: same_id
    domain: software-engineering
    language: python
    split: dev
    group_id: g2
    base_commit: {VALID_SHA}
    public_test_cmd: pytest -q
""".strip()
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate task_id"):
        load_catalog(dup_catalog)

    bad_sha_catalog = tmp_path / "bad_sha.yaml"
    bad_sha_catalog.write_text(
        """
tasks:
  - task_id: t1
    domain: software-engineering
    language: python
    split: dev
    group_id: g1
    base_commit: not-a-sha
    public_test_cmd: pytest -q
""".strip()
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="40-char"):
        load_catalog(bad_sha_catalog)
