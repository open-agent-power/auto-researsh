"""Keep new UCI fetches and legacy GovInfo journals under one original grant."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autoresearch import govinfo_public_ingest as public, uci_auto_mpg as uci
from autoresearch.contracts import ResearchError
from autoresearch.oks_source_entry import RecipeCard


@unittest.skipUnless(os.name == "posix", "The installed OKS uses POSIX host paths and locking.")
class UciPublicAcquisitionTests(unittest.TestCase):
    def setUp(self):
        prov = Path(self.enterContext(TemporaryDirectory()))
        self.manager = prov / "manager"
        self.manager.mkdir(mode=0o700)
        self.catalog = SimpleNamespace(root=prov / "catalog")
        self.catalog.root.mkdir(mode=0o700)
        self.raw = b"fixed archive fixture"
        self.sha = sha256(self.raw).hexdigest()
        self.enterContext(patch.multiple(uci, ARCHIVE_SHA256=self.sha, ARCHIVE_BYTES=len(self.raw)))
        cards = tuple(RecipeCard(recipe, f"wiki/prediction/strategies/{recipe}.md", sha256(uci.card_bytes(recipe)).hexdigest())
                      for recipe in uci.RECIPES)
        self.entry = uci.Entry(uci.ARCHIVE_PATH, self.sha, uci.RAW_REFERENCE_PATH, sha256(uci.RAW_REFERENCE).hexdigest(), cards)
        self.intake = public.PublicLibraryIntake(self.manager, request_id="uci-original", request_sha256="a" * 64)

    def _fetch(self, attempt, _lock, selector):
        self.assertEqual(selector, uci.ENTRY_ID)
        public._publish(attempt / "received.zip", self.raw)

    def test_only_one_fetch_and_offline_reuse(self):
        with patch.object(public, "_dispatch", side_effect=self._fetch) as dispatch:
            r = self.intake(self.catalog, uci.ENTRY_ID, self.entry)
            self.assertEqual(r["http_gets"], 1)
            self.assertEqual(r["schema_version"], "uci-auto-mpg-public-acquisition-v1")
            self.assertEqual(r["raw_sha256"], uci.NAMES_SHA256)
            self.assertEqual(self.intake(self.catalog, uci.ENTRY_ID, self.entry), r)
            dispatch.assert_called_once()
            (self.catalog.root / uci.ARCHIVE_PATH).unlink()
            different = public.PublicLibraryIntake(self.manager, request_id="another-uci", request_sha256="b" * 64)
            self.assertEqual(different(self.catalog, uci.ENTRY_ID, self.entry)["mode"], "cache")
            dispatch.assert_called_once()
        resolution = {"entry_id": uci.ENTRY_ID, "schema_version": uci.SCHEMA, "source": uci.source_reference("oks://" + uci.RAW_REFERENCE_PATH)}
        public.validate_receipt(r, resolution)
        with self.assertRaises(ResearchError) as changed:
            public.validate_receipt({**r, "raw_sha256": "0" * 64}, resolution)
        self.assertEqual(changed.exception.code, "EVIDENCE_CHANGED")

    def test_existing_govinfo_request_cannot_bind_uci_or_ignore_its_grant(self):
        legacy = self.manager / "govinfo-public-cache" / self.intake.request_key
        legacy.mkdir(mode=0o700, parents=True)
        public._record(legacy / "intent.json", {**self.intake.intent, "mode": "official_http"})
        self.intake.check_request_binding()
        with patch.object(public, "_dispatch") as dispatch, self.assertRaises(ResearchError) as rebinding:
            self.intake(self.catalog, uci.ENTRY_ID, self.entry)
        self.assertEqual(rebinding.exception.code, "IDEMPOTENCY_CONFLICT")
        dispatch.assert_not_called()
        changed = public.PublicLibraryIntake(self.manager, request_id="uci-original", request_sha256="b" * 64)
        with self.assertRaises(ResearchError) as altered:
            changed.check_request_binding()
        self.assertEqual(altered.exception.code, "IDEMPOTENCY_CONFLICT")

    def test_changed_pin_and_interrupted_get_never_dispatch_same_request(self):
        with patch.object(public, "_dispatch") as dispatch:
            with self.assertRaises(ResearchError) as forged:
                self.intake(self.catalog, uci.ENTRY_ID, replace(self.entry, archive_path="assets/user-controlled.zip"))
            self.assertEqual(forged.exception.code, "GOVINFO_PUBLIC_ENTRY_UNSUPPORTED")
            dispatch.assert_not_called()
            for _ in range(2):
                with self.assertRaises(ResearchError) as failure:
                    self.intake(self.catalog, uci.ENTRY_ID, self.entry)
                self.assertEqual(failure.exception.code, "UCI_PUBLIC_FETCH_UNKNOWN")
            dispatch.assert_called_once()
