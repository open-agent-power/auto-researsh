"""Recompute the published AMMExpress steels scores on the official Matbench folds."""

import argparse
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch.matbench_steels_scoring import COMMIT, HASHES, NAME, read, score


def execute(data_path, folds_path, published_path, output):
    dataset = read(data_path, "data", zipped=True)
    folds = read(folds_path, "folds")["splits"][NAME]
    published = read(published_path, "published", zipped=True)
    summary, cases = score(dataset, folds, published)
    output.mkdir(parents=True)
    with (output / "published-predictions-by-fold.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(cases[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(cases)
    (output / "published-score-audit.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data", "folds", "published", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    result = execute(args.data, args.folds, args.published, args.output)
    print(json.dumps({key: result[key] for key in ("rows", "verified_scores", "aggregates")}, indent=2))
