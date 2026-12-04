"""M1.2 Recipe Engine: validate source recipes and freeze deterministic ResolvedRecipe artifacts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from jsonschema import ValidationError

from autoresearch._contracts import load_validator

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONTRACTS_DIR = PROJECT_ROOT / "contracts"


def canonical_json_bytes(data: dict[str, Any]) -> bytes:
    """Serialize a JSON object canonically (UTF-8, sorted keys, compact separators)."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def recipe_content_sha256(recipe: dict[str, Any]) -> str:
    """Compute the canonical SHA-256 hash of a validated source Recipe."""
    return hashlib.sha256(canonical_json_bytes(recipe)).hexdigest()


def load_recipe(recipe_path: Path, *, contracts_dir: Path | None = None) -> dict[str, Any]:
    """Load and validate a source Research Recipe against contracts/recipe.schema.json."""
    contracts = contracts_dir or DEFAULT_CONTRACTS_DIR
    validator = load_validator(contracts, "recipe")
    try:
        recipe = json.loads(recipe_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"{recipe_path}: failed to read recipe JSON: {error}") from error
    if not isinstance(recipe, dict):
        raise ValueError(f"{recipe_path}: recipe root must be a JSON object")
    if "promotion_thresholds" in recipe:
        raise ValueError(f"{recipe_path}: promotion_thresholds is forbidden inside a Recipe")
    try:
        validator.validate(recipe)
    except ValidationError as error:
        raise ValueError(f"{recipe_path} {error.json_path}: {error.message}") from error
    return recipe


def resolve_recipe(
    recipe_path: Path,
    *,
    stage_model_map: dict[str, str] | None = None,
    default_model: str | None = None,
    router_mode: str = "passthrough",
    param_overrides: dict[str, Any] | None = None,
    router_rule_ids: list[str] | None = None,
    capability_profile_refs: list[dict[str, str]] | None = None,
    contracts_dir: Path | None = None,
) -> dict[str, Any]:
    """Freeze a source recipe into a validated, deterministic ResolvedRecipe object."""
    contracts = contracts_dir or DEFAULT_CONTRACTS_DIR
    recipe = load_recipe(recipe_path, contracts_dir=contracts)
    stages = list(recipe["stages"])

    if stage_model_map is not None:
        missing = [stage for stage in stages if stage not in stage_model_map or not stage_model_map[stage]]
        if missing:
            raise ValueError(f"stage_model_map missing models for stages: {', '.join(missing)}")
        resolved_models = {stage: str(stage_model_map[stage]) for stage in stages}
    elif default_model:
        resolved_models = {stage: str(default_model) for stage in stages}
    else:
        raise ValueError("Either stage_model_map or default_model must be provided.")

    resolved_params = dict(recipe["tunable_params"])
    if param_overrides:
        unknown = set(param_overrides) - set(resolved_params)
        if unknown:
            raise ValueError(f"Unknown tunable_params overrides: {', '.join(sorted(unknown))}")
        resolved_params.update(param_overrides)

    resolved: dict[str, Any] = {
        "schema_version": "auto-research.resolved-recipe/v0.4",
        "recipe_id": recipe["recipe_id"],
        "recipe_version": recipe["version"],
        "recipe_content_sha256": recipe_content_sha256(recipe),
        "router_mode": router_mode,
        "stage_model_map": resolved_models,
        "resolved_params": resolved_params,
        "guardrails": dict(recipe["guardrails"]),
        "stage_skills": {stage: list(skills) for stage, skills in recipe["stage_skills"].items()},
    }
    if router_rule_ids is not None:
        resolved["router_rule_ids"] = list(router_rule_ids)
    if capability_profile_refs is not None:
        resolved["capability_profile_refs"] = list(capability_profile_refs)

    validator = load_validator(contracts, "resolved-recipe")
    try:
        validator.validate(resolved)
    except ValidationError as error:
        raise ValueError(f"ResolvedRecipe validation failed at {error.json_path}: {error.message}") from error
    return resolved


def write_resolved_recipe(
    run_dir: Path,
    resolved: dict[str, Any],
    *,
    contracts_dir: Path | None = None,
    overwrite: bool = False,
) -> tuple[Path, str]:
    """Write resolved_recipe.json deterministically (UTF-8, LF, sorted keys) and return (path, file_sha256)."""
    contracts = contracts_dir or DEFAULT_CONTRACTS_DIR
    load_validator(contracts, "resolved-recipe").validate(resolved)

    run_dir.mkdir(parents=True, exist_ok=True)
    target = run_dir / "resolved_recipe.json"
    if target.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite existing resolved recipe: {target}")

    payload = (json.dumps(resolved, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    mode = "wb" if overwrite else "xb"
    with target.open(mode) as stream:
        stream.write(payload)
    return target, hashlib.sha256(payload).hexdigest()
