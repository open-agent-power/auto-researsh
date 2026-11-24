"""Open the starter catalog using only reviewed local files and recipe cards."""

from hashlib import sha256
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory

from autoresearch.contracts import ResearchError, canonical
from autoresearch.govinfo_public_ingest import _locked, _sync_directory
from autoresearch.oks_source_entry import LocalOKSSourceCatalog, MAX_CARD_BYTES
from autoresearch.research_project import require, safe_path, write_bytes_once
from autoresearch.source_evidence_adapter import _guard_path, _read_file
from prepare_govinfo_public_catalog import approved_metadata as govinfo_metadata
from prepare_uci_auto_mpg_catalog import approved_metadata as uci_metadata


FOLDER = "starter-library-v1"
MANIFEST = "catalog.json"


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
