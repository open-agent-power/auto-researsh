"""Prepare a fresh local OKS catalog for the reviewed UCI Auto MPG archive."""
import argparse
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path, PurePosixPath
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearch import uci_auto_mpg as uci
from autoresearch.contracts import canonical
from autoresearch.oks_source_entry import LocalOKSSourceCatalog, MAX_ARCHIVE_BYTES, MAX_CARD_BYTES, MAX_CATALOG_BYTES, RecipeCard
from autoresearch.research_project import require, safe_path
from autoresearch.research_recipe import parse_json
from autoresearch.source_evidence_adapter import _read_file


def _safe_relative(value):
    path = PurePosixPath(value)
    require(bool(path.parts) and not path.is_absolute() and ".." not in path.parts and path.as_posix() == value
            and "\\" not in value and ":" not in value, "OKS_UNSAFE_PATH", "Use approved relative catalog file paths.")
    return path


def _store(output, relative, raw):
    target = safe_path(output.joinpath(*_safe_relative(relative).parts))
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(raw)


def _base_assets(base, executable, output):
    LocalOKSSourceCatalog.open(base, executable)
    record = parse_json(_read_file(base, MAX_CATALOG_BYTES), maximum=MAX_CATALOG_BYTES, code="OKS_INVALID_CATALOG")
    require(uci.ENTRY_ID not in record["entries"] and len(record["entries"]) < 32, "OKS_INVALID_CATALOG",
            "Choose an approved base without an existing UCI entry and with one slot left.")
    paths = {}
    for entry in record["entries"].values():
        for key, relative in entry.items():
            if key.endswith("_path"):
                paths[relative] = entry[key.removesuffix("_path") + "_sha256"]
        for card in entry["recipe_cards"]:
            paths[card["wiki_path"]] = card["sha256"]
    for relative, digest in paths.items():
        raw = _read_file(safe_path(base.parent.joinpath(*_safe_relative(relative).parts)), MAX_ARCHIVE_BYTES)
        require(sha256(raw).hexdigest() == digest, "OKS_ASSET_CHANGED", "The approved base catalog asset differs.")
        _store(output, relative, raw)
    return record["entries"]


def approved_metadata():
    assets = {uci.RAW_REFERENCE_PATH: uci.RAW_REFERENCE}
    cards = []
    for recipe in uci.RECIPES:
        contents = uci.card_bytes(recipe)
        relative = f"wiki/prediction/strategies/{recipe}.md"
        assets[relative] = contents
        cards.append(RecipeCard(recipe, relative, sha256(contents).hexdigest()))
    entry = uci.Entry(uci.ARCHIVE_PATH, uci.ARCHIVE_SHA256, uci.RAW_REFERENCE_PATH,
                      sha256(uci.RAW_REFERENCE).hexdigest(), tuple(cards))
    return {uci.ENTRY_ID: {"kind": "uci-auto-mpg", **asdict(entry)}}, assets


def prepare(output, executable, archive=None, base=None):
    output, executable = (safe_path(Path(p).absolute()) for p in (output, executable))
    raw = _read_file(safe_path(Path(archive).absolute()), uci.ARCHIVE_BYTES) if archive else None
    if raw is not None:
        uci.capture(raw)
    launcher = sha256(_read_file(executable, MAX_CARD_BYTES)).hexdigest()
    output.mkdir(mode=0o700)
    entries = _base_assets(safe_path(Path(base).absolute()), executable, output) if base else {}
    reviewed, assets = approved_metadata()
    entries.update(reviewed)
    if raw is not None:
        _store(output, uci.ARCHIVE_PATH, raw)
    for relative, raw in assets.items():
        _store(output, relative, raw)
    manifest = output / "catalog.json"
    manifest.write_text(canonical({"schema_version": "local-oks-source-catalog-v1", "executable_sha256": launcher,
                                   "entries": entries}), encoding="utf-8")
    LocalOKSSourceCatalog.open(manifest, executable)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--oks", required=True, type=Path)
    parser.add_argument("--archive", type=Path, help="Install an existing approved ZIP without a network request.")
    parser.add_argument("--base-catalog", type=Path)
    args = parser.parse_args()
    print(prepare(args.output, args.oks, args.archive, args.base_catalog))
