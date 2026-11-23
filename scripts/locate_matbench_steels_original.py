"""Locate the exact approved Citrine original using a saved native Matbench score."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.matbench_citrine import CITRINE_BYTES, COMPANION_BYTES
from autoresearch.matbench_original_locator import MAX_ARTIFACT_BYTES, locate
from autoresearch.source_evidence_adapter import _read_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("score-artifact", "original", "companion", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--diagnostic-row", help="Use an alternate row from the same saved score for a control.")
    args = parser.parse_args()
    receipt = locate(_read_file(args.score_artifact, MAX_ARTIFACT_BYTES),
                     _read_file(args.original, CITRINE_BYTES), _read_file(args.companion, COMPANION_BYTES),
                     diagnostic_row=args.diagnostic_row)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(receipt, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(f"{receipt['row_id']} {receipt['code']}")


if __name__ == "__main__":
    main()
