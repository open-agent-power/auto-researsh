"""Prepare only the reviewed GovInfo catalog manifest and two recipe cards."""

import argparse
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from autoresearch import govinfo_public_ingest as public
from autoresearch.contracts import canonical
from autoresearch.oks_source_entry import GovInfoEntry, LocalOKSSourceCatalog, MAX_CARD_BYTES, RecipeCard
from autoresearch.research_project import safe_path
from autoresearch.source_evidence_adapter import _read_file


CARD_TASKS = (
    ("tabular-quality-audit", "Audit the checked GovInfo section inventory.",
     "210ff2792598749a2c84ea8eccc550708d85ed5f6a76bff1f818b9747806c9e1"),
    ("cited-document-source-review", "Read the checked GovInfo original heading after the inventory audit.",
     "dde59292d6500909556f99fa8ebd7f809c029c37b96dec652029303d7ff1f5ee"),
)


def approved_metadata():
    cards = []
    assets = {}
    for recipe, task, digest in CARD_TASKS:
        card = f'''---
title: GovInfo CFR Title 17 Reserved XML {recipe}
type: strategy
area: legal
status: provisional
source_type: auto
created: "2026-11-23"
---
Reviewed native recipe {recipe} for the 2025 GovInfo CFR Title 17 Volume 1 § 19.01 Reserved question. {task}
'''.encode()
        if sha256(card).hexdigest() != digest:
            raise ValueError("The approved recipe card changed.")
        path = f"wiki/legal/strategies/{recipe}.md"
        assets[path] = card
        cards.append(RecipeCard(recipe, path, digest))
    entry = GovInfoEntry(2025, 17, 1, "19.01", archive_sha256=public.ARCHIVE_SHA256, raw_sha256=public.EXCERPT_SHA256,
                         native_packet_sha256=public.PACKET_SHA256, recipe_cards=tuple(cards), **public.FILES)
    return {public.ENTRY_ID: asdict(entry)}, assets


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
