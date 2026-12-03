"""Install the pinned Fairlearn aggregate study in an optional local OKS catalog."""
import argparse
from dataclasses import asdict
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from autoresearch import fairlearn_hmda_catalog as hmda
from autoresearch.contracts import canonical
from autoresearch.oks_source_entry import LocalOKSSourceCatalog, MAX_ARCHIVE_BYTES, MAX_CARD_BYTES, MAX_CATALOG_BYTES, RecipeCard
from autoresearch.research_project import require, safe_path
from autoresearch.research_recipe import parse_json
from autoresearch.source_evidence_adapter import _read_file
from prepare_uci_auto_mpg_catalog import _safe_relative, _store


def prepare(output, executable, packet, old_metrics, base=None, *, volume_headings=False):
    output, executable = (safe_path(path.absolute()) for path in (output, executable))
    packet = _read_file(safe_path(packet.absolute()), hmda.PACKET_BYTES)
    old = _read_file(safe_path(old_metrics.absolute()), hmda.PRIOR_BYTES)
    hmda.materials(packet, old)
    assets = {hmda.PACKET: packet, hmda.PRIOR: old, hmda.RAW_PATH: hmda.RAW_BYTES}
    launcher = hmda.digest(_read_file(executable, MAX_CARD_BYTES))
    entries = {}
    if base:
        base = safe_path(base.absolute())
        LocalOKSSourceCatalog.open(base, executable)
        base_record = parse_json(_read_file(base, MAX_CATALOG_BYTES), maximum=MAX_CATALOG_BYTES, code='OKS_INVALID_CATALOG')
        entries = base_record['entries']
        volume_headings = volume_headings or 'features' in base_record
        require(hmda.ENTRY_ID not in entries and len(entries) < 32, 'OKS_INVALID_CATALOG', 'The optional catalog needs one unused entry slot.')
        identities = {}
        for item in entries.values():
            identities.update({path: item[key.removesuffix('_path')+'_sha256'] for key, path in item.items() if key.endswith('_path')})
            identities.update({card['wiki_path']: card['sha256'] for card in item['recipe_cards']})
        for relative, digest in identities.items():
            require(relative not in assets, 'OKS_INVALID_CATALOG', 'Catalog origins overlap.')
            target = safe_path(base.parent.joinpath(*_safe_relative(relative).parts))
            try:
                raw = _read_file(target, MAX_ARCHIVE_BYTES)
            except FileNotFoundError:
                # Starter metadata can deliberately lack a cached public original.
                continue
            require(hmda.digest(raw) == digest, 'OKS_ASSET_CHANGED', 'An original base catalog asset differs.')
            assets[relative] = raw
    cards = []
    for recipe in hmda.RECIPES:
        target, raw = hmda.card_path(recipe), hmda.card_bytes(recipe)
        require(target not in assets, 'OKS_INVALID_CATALOG', 'Catalog cards overlap.')
        assets[target] = raw
        cards.append(RecipeCard(recipe, target, hmda.digest(raw)))
    entry = hmda.Entry(hmda.PACKET, hmda.PACKET_SHA, hmda.PRIOR, hmda.PRIOR_SHA, hmda.RAW_PATH, hmda.digest(hmda.RAW_BYTES), tuple(cards))
    entries[hmda.ENTRY_ID] = {'kind': 'fairlearn-hmda', **asdict(entry)}
    output.mkdir(mode=0o700)
    for relative, raw in assets.items():
        _store(output, relative, raw)
    manifest = output / 'catalog.json'
    record = {'schema_version': 'local-oks-source-catalog-v1', 'executable_sha256': launcher, 'entries': entries}
    if volume_headings:
        record['features'] = {'govinfo_volume_headings': True}
    manifest.write_text(canonical(record))
    LocalOKSSourceCatalog.open(manifest, executable)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('output', 'oks', 'packet', 'old-metrics'):
        parser.add_argument('--'+field, required=True, type=Path)
    parser.add_argument('--base-catalog', type=Path)
    parser.add_argument('--enable-govinfo-volume-headings', action='store_true', help='Open heading lookup for the approved GovInfo annual volume.')
    args = parser.parse_args()
    print(prepare(args.output, args.oks, args.packet, args.old_metrics, args.base_catalog,
                  volume_headings=args.enable_govinfo_volume_headings))
