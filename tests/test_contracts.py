"""Regression tests for the v0.4 contract files and public recipe."""

import json
from pathlib import Path

import pytest
from jsonschema import ValidationError

from autoresearch._contracts import SCHEMAS, load_validator, validate_file

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
RECIPE = ROOT / "recipes" / "swe" / "R-SWE-02-DEFECT-REPAIR.json"


@pytest.mark.parametrize("name", SCHEMAS)
def test_contract_is_valid_draft_2020_12(name):
    load_validator(CONTRACTS, name)


def test_documented_recipe_validates():
    validate_file(RECIPE, load_validator(CONTRACTS, "recipe"))


def test_governance_cannot_be_embedded_in_a_recipe():
    recipe = json.loads(RECIPE.read_text(encoding="utf-8"))
    recipe["promotion_thresholds"] = {"min_score": 0.9}
    with pytest.raises(ValidationError):
        load_validator(CONTRACTS, "recipe").validate(recipe)


def test_jsonl_reports_the_invalid_dispatch_line(tmp_path):
    dispatch = {
        "dispatch_id": "dispatch-1",
        "run_id": "run-1",
        "stage": "build",
        "role": "implementer",
        "owned_paths": ["src/counter.py"],
        "mounted_skills": ["minimal-patch-editor"],
        "acceptance_cmd": "python -m unittest",
        "stop_gate_results": {},
    }
    invalid_dispatch = {**dispatch, "mounted_skills": ["one", "two", "three"]}
    file = tmp_path / "dispatch_contracts.jsonl"
    file.write_text(
        json.dumps(dispatch) + "\n" + json.dumps(invalid_dispatch) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"dispatch_contracts\.jsonl:2 .*mounted_skills"):
        validate_file(file, load_validator(CONTRACTS, "dispatch-contract"))
