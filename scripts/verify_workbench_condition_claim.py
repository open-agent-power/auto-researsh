"""Check an explicit numeric claim against saved native Workbench readbacks."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.source_claim_verification import verify_saved_source_claim


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for path in ("project", "artifact", "receipt", "source", "binding", "request"):
        parser.add_argument(f"--{path}", type=Path, required=True)
    args = parser.parse_args()
    value = verify_saved_source_claim(json.loads(args.project.read_bytes()), json.loads(args.artifact.read_bytes()),
                                      json.loads(args.receipt.read_bytes()), args.source.read_bytes(),
                                      binding=json.loads(args.binding.read_bytes()), claim=json.loads(args.request.read_bytes()))
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
