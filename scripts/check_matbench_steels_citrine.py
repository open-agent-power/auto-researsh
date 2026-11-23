"""Trace published Matbench steel rows to the public Citrine version 3 records."""

import argparse
import json
from pathlib import Path

from run_matbench_steels_official import read
from autoresearch.matbench_citrine import CITRINE, CITRINE_SHA, COMPANION, COMPANION_SHA, composition_key, exact_matches


def execute(benchmark, companion, original, selected):
    dataset = read(benchmark, "data", zipped=True)
    return exact_matches(dataset, companion.read_bytes(), original.read_bytes(), selected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("benchmark", "companion", "original", "output"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--row", action="append", required=True)
    args = parser.parse_args()
    summary = execute(args.benchmark, args.companion, args.original, args.row)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    print(json.dumps(summary["matbench_rows_by_number_of_citrine_matches"], sort_keys=True))
