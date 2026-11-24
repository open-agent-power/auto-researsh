"""Seal the public UCI Auto MPG horsepower and MPG data from an existing ZIP."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import uci_auto_mpg as uci
from autoresearch.contracts import ResearchError
from autoresearch.source_evidence_adapter import _read_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="New workbench source packet JSON file.")
    args = parser.parse_args()
    try:
        packet = uci.capture_association(_read_file(args.archive.absolute(), uci.ARCHIVE_BYTES))
        with args.output.open("xb") as out:
            out.write(packet)
    except (OSError, ResearchError) as error:
        parser.exit(2, f"{error}\n")
    print(sha256(packet).hexdigest())


if __name__ == "__main__":
    main()
