"""Attach a saved AgentArts console excerpt to a managed local tabular audit."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from autoresearch.contracts import ResearchError
from autoresearch.local_workbench import LocalWorkbench, MAX_AGENTARTS_RECEIPT_BYTES
from autoresearch.research_project import safe_path
from autoresearch.source_evidence_adapter import _read_file


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Existing local workbench manager directory.")
    parser.add_argument("--project-id", required=True, help="Managed project with the same sealed CSV.")
    parser.add_argument("--receipt", required=True, help="Saved successful two-round console excerpt JSON.")
    args = parser.parse_args()
    try:
        root = safe_path(Path(args.root).absolute())
        if not safe_path(root / "workbench.sqlite").is_file():
            raise ResearchError("WORKBENCH_NOT_FOUND", "Use an existing local workbench manager root.")
        raw = _read_file(safe_path(Path(args.receipt).absolute()), MAX_AGENTARTS_RECEIPT_BYTES)
        result = LocalWorkbench(root).import_agentarts_receipt(project_id=args.project_id, raw=raw)
        result = {key: value for key, value in result.items() if key != "receipt"}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except ResearchError as error:
        result = {"ok": False, "code": error.code, "message": str(error)}
    except (OSError, ValueError):
        result = {"ok": False, "code": "WORKBENCH_OPERATION_FAILED", "message": "Check the workbench and receipt paths."}
    print(json.dumps(result, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
