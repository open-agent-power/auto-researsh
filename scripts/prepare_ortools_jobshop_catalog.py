"""Install the exact official minimal Job Shop example in a fresh local OKS catalog."""

import argparse
from dataclasses import asdict
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import jobshop_catalog as jobshop
from autoresearch.contracts import canonical
from autoresearch.oks_source_entry import LocalOKSSourceCatalog, MAX_ARCHIVE_BYTES, MAX_CARD_BYTES, MAX_CATALOG_BYTES, RecipeCard
from autoresearch.research_project import require, safe_path
from autoresearch.research_recipe import parse_json
from autoresearch.source_evidence_adapter import _read_file
from prepare_uci_auto_mpg_catalog import _safe_relative, _store


def prepare(output, executable, original, base=None):
    output, executable, original = (safe_path(path.absolute()) for path in (output, executable, original))
    raw = _read_file(original, jobshop.ARCHIVE_BYTES)
    require(len(raw) == jobshop.ARCHIVE_BYTES and jobshop.digest(raw) == jobshop.ARCHIVE_SHA,
            "OKS_ASSET_CHANGED", "Use the original bytes of the pinned OR-Tools example.")
    assets = {jobshop.ARCHIVE: raw, jobshop.RAW_PATH: jobshop.RAW_BYTES}
    cards = []
    for recipe in jobshop.RECIPES:
        path, card = jobshop.card_path(recipe), jobshop.card_bytes(recipe)
        assets[path] = card
        cards.append(RecipeCard(recipe, path, jobshop.digest(card)))
    record = {"schema_version": "local-oks-source-catalog-v1", "executable_sha256": jobshop.digest(_read_file(executable, MAX_CARD_BYTES)),
              "entries": {}}
    if base:
        base = safe_path(base.absolute())
        LocalOKSSourceCatalog.open(base, executable)
        record = parse_json(_read_file(base, MAX_CATALOG_BYTES), maximum=MAX_CATALOG_BYTES, code="OKS_INVALID_CATALOG")
        require(jobshop.ENTRY_ID not in record["entries"] and len(record["entries"]) < 32,
                "OKS_INVALID_CATALOG", "The base catalog needs one unused entry slot.")
        identities = {}
        for entry in record["entries"].values():
            identities.update({path: entry[key.removesuffix("_path") + "_sha256"] for key, path in entry.items() if key.endswith("_path")})
            identities.update({card["wiki_path"]: card["sha256"] for card in entry["recipe_cards"]})
        for relative, expected in identities.items():
            require(relative not in assets, "OKS_INVALID_CATALOG", "The catalog material paths overlap.")
            path = safe_path(base.parent.joinpath(*_safe_relative(relative).parts))
            try:
                existing = _read_file(path, MAX_ARCHIVE_BYTES)
            except FileNotFoundError:
                continue  # Starter metadata may refer to an uncached public original.
            require(jobshop.digest(existing) == expected, "OKS_ASSET_CHANGED", "A base catalog asset changed.")
            assets[relative] = existing
    entry = jobshop.Entry(jobshop.ARCHIVE, jobshop.ARCHIVE_SHA, jobshop.RAW_PATH, jobshop.digest(jobshop.RAW_BYTES), tuple(cards))
    record["entries"][jobshop.ENTRY_ID] = {"kind": "ortools-jobshop", **asdict(entry)}
    require(not output.exists(), "OKS_INVALID_CATALOG", "Choose a fresh output catalog directory.")
    with TemporaryDirectory(prefix=".jobshop-catalog-", dir=output.parent) as staging:
        folder = Path(staging) / "catalog"
        folder.mkdir(mode=0o700)
        for path, data in assets.items():
            _store(folder, path, data)
        _store(folder, "catalog.json", canonical(record).encode())
        LocalOKSSourceCatalog.open(folder / "catalog.json", executable)
        require(not output.exists(), "OKS_INVALID_CATALOG", "The output catalog directory was already created.")
        folder.rename(output)
    return output / "catalog.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("output", "oks", "original"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--base-catalog", type=Path)
    args = parser.parse_args()
    print(prepare(args.output, args.oks, args.original, args.base_catalog))
