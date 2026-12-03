"""Starter preparation publishes only pinned cold metadata."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from autoresearch.contracts import ResearchError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import starter_research_library as starter


@unittest.skipUnless(os.name == "posix", "The local OKS catalog is reviewed on POSIX.")
class StarterLibraryTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.parent / "manager"
        self.oks = self.parent / "oks"
        self.oks.write_bytes(b"mocked-local-oks-launcher")
        self.open_catalog = self.enterContext(patch.object(starter.LocalOKSSourceCatalog, "open"))

    def _saved(self):
        folder = self.root / starter.FOLDER
        return {p.relative_to(folder).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in folder.rglob("*") if p.is_file()}

    def test_cold_metadata_is_private_and_concurrent_restart_is_byte_identical(self):
        with ThreadPoolExecutor(max_workers=2) as workers:
            a = workers.submit(starter.open_starter, self.root, self.oks)
            b = workers.submit(starter.open_starter, self.root, self.oks)
            a.result()
            b.result()
        folder = self.root / starter.FOLDER
        original = self._saved()
        self.assertEqual(len(original), 7)
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        manifest = json.loads(original[starter.MANIFEST][0])
        self.assertEqual(set(manifest["entries"]), {"govinfo-title17-19-01", "uci-auto-mpg-ridge"})
        self.assertFalse((folder / "assets").exists())
        self.assertFalse((folder / "material").exists())
        self.assertEqual(self.open_catalog.call_count, 3)  # One staging verification and two final opens.
        starter.open_starter(self.root, self.oks)
        self.assertEqual(self._saved(), original)

    def test_existing_mismatch_is_not_overwritten_and_other_files_are_kept(self):
        starter.open_starter(self.root, self.oks)
        self.open_catalog.reset_mock()
        altered = self.root / starter.FOLDER / "raw/uci-auto-mpg.md"
        altered.write_bytes(b"operator content")
        history = self.root / "workbench.sqlite"
        history.write_bytes(b"existing manager bytes")
        prior = self._saved()
        with self.assertRaises(ResearchError) as error:
            starter.open_starter(self.root, self.oks)
        self.assertEqual(error.exception.code, "STARTER_LIBRARY_CHANGED")
        self.assertDictEqual(self._saved(), prior)
        self.assertEqual(history.read_bytes(), b"existing manager bytes")
        self.open_catalog.assert_not_called()

    def test_invalid_launcher_does_not_publish_staged_directory(self):
        self.open_catalog.side_effect = ResearchError("OKS_VERSION_MISMATCH", "fixture")
        with self.assertRaises(ResearchError) as error:
            starter.open_starter(self.root, self.oks)
        self.assertEqual(error.exception.code, "OKS_VERSION_MISMATCH")
        self.assertFalse((self.root / starter.FOLDER).exists())
        self.assertFalse(tuple(self.root.glob(".starter-library-*/")))
