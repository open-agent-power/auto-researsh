"""Validate Auto Research v0.4 schemas and their run artifacts."""

import argparse
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

SCHEMAS = (
    "recipe",
    "resolved-recipe",
    "dispatch-contract",
    "oks-recall",
    "oks-candidate",
    "task-trial",
    "batch-verdict",
    "lineage-receipt",
)
REQUIRED_RUN_FILES = {
    "resolved_recipe.json": "resolved-recipe",
    "dispatch_contracts.jsonl": "dispatch-contract",
    "lineage_receipt.json": "lineage-receipt",
    "task_trial.json": "task-trial",
}
OPTIONAL_RUN_FILES = {
    "oks_recall.json": "oks-recall",
    "oks_candidate.json": "oks-candidate",
    "batch_verdict.json": "batch-verdict",
}


def load_validator(directory: Path, name: str) -> Draft202012Validator:
    path = directory / f"{name}.schema.json"
    try:
        schema = json.loads(path.read_text(encoding="utf-8-sig"))
        Draft202012Validator.check_schema(schema)
    except (OSError, ValueError, SchemaError) as error:
        raise ValueError(f"{path}: {error}") from error
    return Draft202012Validator(schema)


def validate_file(path: Path, validator: Draft202012Validator) -> None:
    content = path.read_text(encoding="utf-8-sig")
    records = enumerate(content.splitlines(), start=1) if path.suffix == ".jsonl" else [(None, content)]
    seen = False
    for line, record in records:
        if line is not None and not record.strip():
            continue
        seen = True
        location = path if line is None else f"{path}:{line}"
        try:
            validator.validate(json.loads(record))
        except json.JSONDecodeError as error:
            raise ValueError(f"{location}: {error}") from error
        except ValidationError as error:
            raise ValueError(f"{location} {error.json_path}: {error.message}") from error
    if not seen:
        raise ValueError(f"{path}: expected at least one JSONL record")


def main(default_contracts_dir: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-dir", type=Path, help="Validate the contract files from a completed run.")
    mode.add_argument("--schema", choices=SCHEMAS, help="Validate a single JSON or JSONL file.")
    mode.add_argument("--schemas-only", action="store_true", help="Check all eight schema definitions.")
    parser.add_argument("--file", type=Path, help="Input file to use with --schema.")
    parser.add_argument("--contracts-dir", type=Path, default=default_contracts_dir or Path("contracts"))
    args = parser.parse_args()
    if bool(args.file) != bool(args.schema):
        parser.error("--file and --schema must be used together.")

    try:
        if args.schemas_only:
            for name in SCHEMAS:
                load_validator(args.contracts_dir, name)
        elif args.file:
            validate_file(args.file, load_validator(args.contracts_dir, args.schema))
        else:
            files = dict(REQUIRED_RUN_FILES)
            files.update(
                (name, schema) for name, schema in OPTIONAL_RUN_FILES.items()
                if (args.run_dir / name).exists()
            )
            for name, schema in files.items():
                validate_file(args.run_dir / name, load_validator(args.contracts_dir, schema))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print("Contract validation passed.")
    return 0
