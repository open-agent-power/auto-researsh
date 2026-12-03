"""Prepare only the reviewed GovInfo catalog manifest and two recipe cards."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from autoresearch.contracts import canonical
from autoresearch.oks_source_entry import LocalOKSSourceCatalog, MAX_CARD_BYTES
from autoresearch.research_project import safe_path
from autoresearch.source_evidence_adapter import _read_file
from autoresearch.starter_research_library import govinfo_metadata as approved_metadata


def prepare(output, executable):
    output = safe_path(Path(output).absolute())
    executable = safe_path(Path(executable).absolute())
    launcher_sha = sha256(_read_file(executable, MAX_CARD_BYTES)).hexdigest()
    entries, assets = approved_metadata()
    output.mkdir(mode=0o700, parents=True)
    for relative, raw in assets.items():
        path = output / relative
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        path.write_bytes(raw)
    manifest = output / "catalog.json"
    manifest.write_text(canonical({"schema_version": "local-oks-source-catalog-v1", "executable_sha256": launcher_sha,
                                   "entries": entries}), encoding="utf-8")
    LocalOKSSourceCatalog.open(manifest, executable)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--oks", required=True, type=Path)
    args = parser.parse_args()
    print(prepare(args.output, args.oks))
