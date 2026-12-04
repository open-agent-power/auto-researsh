"""Unit tests for M1.2 core.recipe_engine."""

import json
from pathlib import Path

import pytest

from autoresearch.core.recipe_engine import (
    load_recipe,
    recipe_content_sha256,
    resolve_recipe,
    write_resolved_recipe,
)

pytestmark = pytest.mark.swe_engine

ROOT = Path(__file__).resolve().parents[2]
SOURCE_RECIPE = ROOT / "recipes" / "swe" / "R-SWE-02-DEFECT-REPAIR.json"


def test_resolve_recipe_is_deterministic_and_writes_exclusively(tmp_path: Path) -> None:
    first = resolve_recipe(SOURCE_RECIPE, default_model="qwen-plus-2025-07-14")
    second = resolve_recipe(SOURCE_RECIPE, default_model="qwen-plus-2025-07-14")
    assert first == second
    assert first["recipe_content_sha256"] == recipe_content_sha256(load_recipe(SOURCE_RECIPE))

    run_dir = tmp_path / "run-01"
    path_a, sha_a = write_resolved_recipe(run_dir, first)
    assert path_a.exists()
    assert len(sha_a) == 64

    # Refuses to overwrite existing resolved_recipe.json by default.
    with pytest.raises(FileExistsError):
        write_resolved_recipe(run_dir, first)

    # Identical inputs written to another run_dir produce byte-identical file SHA-256.
    _, sha_b = write_resolved_recipe(tmp_path / "run-02", second)
    assert sha_a == sha_b


def test_rejects_promotion_thresholds_inside_recipe(tmp_path: Path) -> None:
    recipe = json.loads(SOURCE_RECIPE.read_text(encoding="utf-8"))
    recipe["promotion_thresholds"] = {"min_gain": 0.1}
    bad_file = tmp_path / "bad_recipe.json"
    bad_file.write_text(json.dumps(recipe), encoding="utf-8")

    with pytest.raises(ValueError, match="promotion_thresholds"):
        load_recipe(bad_file)


def test_rejects_missing_stage_model_or_invalid_param_override() -> None:
    with pytest.raises(ValueError, match="missing models"):
        resolve_recipe(SOURCE_RECIPE, stage_model_map={"plan": "m1"})

    with pytest.raises(ValueError, match="Unknown tunable_params"):
        resolve_recipe(
            SOURCE_RECIPE,
            default_model="m1",
            param_overrides={"nonexistent_param": 42},
        )

    with pytest.raises(ValueError, match="validation failed"):
        resolve_recipe(
            SOURCE_RECIPE,
            default_model="m1",
            param_overrides={"task_granularity": "ultra"},
        )
