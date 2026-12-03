"""Open the starter catalog using only reviewed local files and recipe cards."""

from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory

from .contracts import ResearchError, canonical
from .govinfo_public_ingest import _locked, _sync_directory
from .oks_source_entry import LocalOKSSourceCatalog, MAX_CARD_BYTES
from .research_project import require, safe_path, write_bytes_once
from .source_evidence_adapter import _guard_path, _read_file
from . import govinfo_public_ingest as public, uci_auto_mpg as uci
from .oks_source_entry import GovInfoEntry, RecipeCard


FOLDER = "starter-library-v1"
MANIFEST = "catalog.json"


CARD_TASKS = (
    ("tabular-quality-audit", "Audit the checked GovInfo section inventory.",
     "210ff2792598749a2c84ea8eccc550708d85ed5f6a76bff1f818b9747806c9e1"),
    ("cited-document-source-review", "Read the checked GovInfo original heading after the inventory audit.",
     "dde59292d6500909556f99fa8ebd7f809c029c37b96dec652029303d7ff1f5ee"),
)


def govinfo_metadata():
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



def uci_metadata():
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



def _expected(executable):
    launcher_sha = sha256(_read_file(executable, MAX_CARD_BYTES)).hexdigest()
    govinfo, govinfo_assets = govinfo_metadata()
    uci, uci_assets = uci_metadata()
    manifest = {"schema_version": "local-oks-source-catalog-v1", "executable_sha256": launcher_sha,
                "entries": {**govinfo, **uci}}
    return {**govinfo_assets, **uci_assets, MANIFEST: canonical(manifest).encode()}


def _check_existing(folder, expected):
    code = "STARTER_LIBRARY_CHANGED"
    message = "The existing starter directory differs from its reviewed local metadata. Keep it intact."
    try:
        info = _guard_path(folder, directory=True)
        require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, code, message)
        for relative, raw in expected.items():
            require(_read_file(folder / relative, len(raw)) == raw, code, message)
    except (OSError, ResearchError):
        raise ResearchError(code, message) from None


def open_starter(root, executable):
    root = safe_path(Path(root).absolute())
    executable = safe_path(Path(executable).absolute())
    require(os.name == "posix", "OKS_HOST_UNSUPPORTED", "Use the reviewed POSIX host for local OKS.")
    require(not (root / "project.sqlite").exists() and not (root / "project.sqlite").is_symlink(), "WORKBENCH_OVERLAP",
            "Use a separate manager directory.")
    expected = _expected(executable)
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = _guard_path(root, directory=True)
    require(info.st_uid == os.getuid() and not info.st_mode & 0o022, "STARTER_LIBRARY_UNSAFE", "Use an owner-controlled manager directory.")
    folder = root / FOLDER
    with _locked(root, ".starter-library.lock"):
        if folder.exists() or folder.is_symlink():
            _check_existing(folder, expected)
        else:
            with TemporaryDirectory(prefix=".starter-library-", dir=root) as scratch:
                stage = Path(scratch) / FOLDER
                stage.mkdir(mode=0o700)
                for relative, raw in expected.items():
                    asset = stage / relative
                    asset.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                    write_bytes_once(asset, raw)
                LocalOKSSourceCatalog.open(stage / MANIFEST, executable)
                require(not folder.exists() and not folder.is_symlink(), "STARTER_LIBRARY_CHANGED", "The starter path appeared during preparation.")
                stage.rename(folder)
                _sync_directory(root)
        catalog = LocalOKSSourceCatalog.open(folder / MANIFEST, executable)
        catalog.volume_headings_enabled = True
        return catalog
