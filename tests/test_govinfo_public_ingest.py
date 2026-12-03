"""Pinned public materialization, no-repeat failures and local OKS dispatch boundaries."""

from contextlib import ExitStack
from dataclasses import replace
from email.message import Message
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from autoresearch import govinfo_public_ingest as public
from autoresearch.contracts import ResearchError
from autoresearch.oks_source_entry import GovInfoEntry, LocalOKSSourceCatalog, RecipeCard


class GovInfoTransportTests(unittest.TestCase):
    def test_bounded_anonymous_fixed_endpoint_and_no_redirect(self):
        raw = b"closed official fixture"
        response = Mock(status=200, headers=Message())
        response.headers['Content-Type'] = 'text/xml'
        response.getheader.side_effect = lambda header, default=None: default
        response.read.return_value = raw
        with patch.dict(os.environ, {'HTTPS_PROXY': ''}), patch.object(public, 'HTTPSConnection') as connection, \
                patch.object(public, 'ARCHIVE_BYTES', len(raw)), \
                patch.object(public, 'ARCHIVE_SHA256', sha256(raw).hexdigest()):
            connection.return_value.getresponse.return_value = response
            self.assertEqual(public._request_archive(), raw)
            self.assertEqual(connection.call_args.args, ('www.govinfo.gov',))
            connection.return_value.request.assert_called_once_with(
                'GET', '/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml',
                headers={'Accept': 'application/xml, text/xml', 'Accept-Encoding': 'identity'})
            response.read.assert_called_once_with(len(raw) + 1)
            response.read.reset_mock()
            response.status = 302
            with self.assertRaises(ResearchError) as redirected:
                public._request_archive()
            self.assertEqual(redirected.exception.code, 'GOVINFO_PUBLIC_HTTP_ERROR')
            response.read.assert_not_called()
            response.status = 200
            response.read.return_value = raw + b'extra'
            with self.assertRaises(ResearchError) as overrun:
                public._request_archive()
            self.assertEqual(overrun.exception.code, 'GOVINFO_PUBLIC_ARCHIVE_MISMATCH')

    def test_proxy_credentials_are_rejected_before_connecting(self):
        with patch.dict(os.environ, {'HTTPS_PROXY': 'http://user:pass@proxy.invalid:80'}), \
                patch.object(public, 'HTTPSConnection') as connection, self.assertRaises(ResearchError) as blocked:
            public._request_archive()
        self.assertEqual(blocked.exception.code, 'GOVINFO_PUBLIC_EGRESS_INVALID')
        connection.assert_not_called()


@unittest.skipUnless(os.name == 'posix', 'Public acquisition uses POSIX file identity and locking.')
class GovInfoAcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache_root = folder / 'manager'
        self.cache_root.mkdir(mode=0o700)
        self.catalog = SimpleNamespace(root=folder / 'catalog')
        self.catalog.root.mkdir(mode=0o700)
        self.archive, self.excerpt, self.packet = b'official bytes', b'raw excerpt', b'packet'
        for name, value in (('ARCHIVE_BYTES', len(self.archive)), ('ARCHIVE_SHA256', sha256(self.archive).hexdigest()),
                            ('EXCERPT_SHA256', sha256(self.excerpt).hexdigest()), ('PACKET_SHA256', sha256(self.packet).hexdigest())):
            self.stack.enter_context(patch.object(public, name, value))
        self.entry = GovInfoEntry(2025, 17, 1, '19.01', archive_sha256=public.ARCHIVE_SHA256,
                                  raw_sha256=public.EXCERPT_SHA256, native_packet_sha256=public.PACKET_SHA256,
                                  recipe_cards=(), **public.FILES)
        self.derive = self.stack.enter_context(patch.object(public, '_derive', return_value=(self.excerpt, self.packet)))

    def _call(self, request_id='request-1', request_sha256='a' * 64):
        return public.GovInfoPublicIntake(self.cache_root, request_id=request_id, request_sha256=request_sha256)(
            self.catalog, public.ENTRY_ID, self.entry)

    def _dispatch_archive(self, attempt, _lock):
        public._publish(attempt / 'received.xml', self.archive)

    def test_cold_publication_cache_and_immutable_original_request(self):
        with patch.object(public, '_dispatch', side_effect=self._dispatch_archive) as dispatch:
            first = self._call()
            self.assertEqual((first['mode'], first['http_gets']), ('official_http', 1))
            self.assertEqual(self._call(), first)
            dispatch.assert_called_once()
            with self.assertRaises(ResearchError) as conflict:
                self._call(request_sha256='b' * 64)
            self.assertEqual(conflict.exception.code, 'IDEMPOTENCY_CONFLICT')
            for path in public.FILES.values():
                (self.catalog.root / path).unlink()
            cached = self._call(request_id='request-2')
            self.assertEqual((cached['mode'], cached['http_gets']), ('cache', 0))
            dispatch.assert_called_once()
        shared = self.catalog.root
        self.assertEqual((shared / public.FILES['archive_path']).read_bytes(), self.archive)
        self.assertEqual((shared / public.FILES['raw_path']).read_bytes(), self.excerpt)
        self.assertEqual((shared / public.FILES['native_packet_path']).read_bytes(), self.packet)
        self.assertEqual((self.cache_root / 'govinfo-public-cache').stat().st_mode & 0o077, 0)

    def test_verified_download_survives_derived_publication_failure(self):
        self.derive.side_effect = OSError('publication interrupted')
        with patch.object(public, '_dispatch', side_effect=self._dispatch_archive) as dispatch:
            with self.assertRaises(OSError):
                self._call()
            self.derive.side_effect = None
            self.assertEqual(self._call()['mode'], 'official_http')
            dispatch.assert_called_once()

    def test_transport_unknown_or_saved_error_never_resends_same_id(self):
        def known_failure(attempt, _lock):
            public._record(attempt / 'failure.json', {'code': 'GOVINFO_PUBLIC_HTTP_ERROR'})

        for request_id, outcome, code in (('known', known_failure, 'GOVINFO_PUBLIC_HTTP_ERROR'),
                                          ('unknown', None, 'GOVINFO_PUBLIC_FETCH_UNKNOWN')):
            with self.subTest(code=code), patch.object(public, '_dispatch', side_effect=outcome) as dispatch:
                for _ in range(2):
                    with self.assertRaises(ResearchError) as error:
                        self._call(request_id=request_id)
                    self.assertEqual(error.exception.code, code)
                dispatch.assert_called_once()
        self.assertFalse((self.catalog.root / public.FILES['archive_path']).exists())

    def test_existing_wrong_or_redirected_sources_are_never_overwritten(self):
        material = self.catalog.root / 'material'
        material.mkdir(mode=0o700)
        wrong = self.catalog.root / public.FILES['archive_path']
        wrong.write_bytes(b'changed')
        with patch.object(public, '_dispatch') as dispatch, self.assertRaises(ResearchError) as rejected:
            self._call()
        self.assertEqual(rejected.exception.code, 'GOVINFO_PUBLIC_ASSET_CHANGED')
        dispatch.assert_not_called()
        self.assertEqual(wrong.read_bytes(), b'changed')

    def test_oks_calls_public_intake_only_after_unique_authorized_scope(self):
        launcher = self.cache_root / 'oks'
        launcher.write_bytes(b'fixture')
        wiki = self.catalog.root / 'wiki'
        wiki.mkdir(mode=0o700)
        cards = []
        for key in ('tabular-quality-audit', 'cited-document-source-review'):
            path = wiki / f'{key}.md'
            path.write_bytes(key.encode())
            cards.append(RecipeCard(key, 'wiki/' + path.name, sha256(key.encode()).hexdigest()))
        self.entry = replace(self.entry, recipe_cards=tuple(cards))
        with patch('autoresearch.oks_source_entry._bounded_command', return_value=b'oks 0.6.23'):
            catalog = LocalOKSSourceCatalog(kb_root=self.catalog.root, executable=launcher,
                executable_sha256=sha256(b'fixture').hexdigest(), entries={public.ENTRY_ID: self.entry})
        question = 'What does 2025 CFR Title 17 Volume 1 § 19.01 say?'
        with patch.object(catalog, '_recall', return_value={'episodic': [], 'knowledge': []}) as recall:
            callback = Mock(return_value=public._receipt('catalog'))
            denied = catalog.resolve(question=question, allowed_entry_ids=set(), public_intake=callback)
            self.assertEqual(denied.receipt['code'], 'METHOD_NOT_AUTHORIZED')
            recall.assert_not_called()
            callback.assert_not_called()
            wrong = catalog.resolve(question=question.replace('19.01', '19.02'), public_intake=callback)
            self.assertEqual(wrong.receipt['code'], 'OKS_NO_MATCH')
            callback.assert_not_called()
            catalog.entries['another'] = replace(self.entry, raw_path='raw/another.md')
            catalog.resolve(question=question, public_intake=callback)
            callback.assert_not_called()
            selected = catalog.resolve(question=question, allowed_entry_ids={public.ENTRY_ID}, public_intake=callback)
            callback.assert_called_once_with(catalog, public.ENTRY_ID, self.entry)
            self.assertEqual(selected.receipt['public_acquisition']['mode'], 'catalog')
