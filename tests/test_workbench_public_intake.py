"""Normal HTTP grant, saved receipt, and original public request binding."""

import copy
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autoresearch import govinfo_public_ingest as public, workbench_research_library as library
from autoresearch.contracts import ResearchError, fingerprint
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.oks_source_entry import Resolution
from test_local_research_library import CatalogStub, ENTRY, QUESTION
import test_local_research_start as start_fixtures


class PublicCatalogStub(CatalogStub):
    def __init__(self, native_body):
        super().__init__(native_body)
        self.entries[ENTRY] = replace(self.entries[ENTRY], **public.FILES)
        self.public_calls = []

    def resolve(self, *, question, entry_id=None, allowed_entry_ids=None, public_intake=None):
        if entry_id is None:
            assert allowed_entry_ids == {ENTRY}
        result = super().resolve(entry_id=ENTRY if entry_id is None else entry_id, question=question)
        if result.materials is None:
            return result
        ready = {key: value for key, value in result.receipt.items() if key != 'resolution_sha256'}
        ready['source']['uri'] = 'oks://' + public.FILES['raw_path']
        if public_intake is not None:
            self.public_calls.append((entry_id, public_intake))
            ready['public_acquisition'] = public._receipt('official_http')
        return Resolution({**ready, 'resolution_sha256': fingerprint(ready)}, result.materials)


class WorkbenchPublicIntakeTests(unittest.TestCase):
    serve = start_fixtures.LocalResearchStartTests.serve
    request = start_fixtures.LocalResearchStartTests.request
    session = start_fixtures.LocalResearchStartTests.session
    capture = start_fixtures.LocalResearchStartTests.capture

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manager = LocalWorkbench(root / 'manager')
        native_body = start_fixtures.LocalResearchStartTests.body(self)
        self.catalog = PublicCatalogStub(native_body)
        entry = self.catalog.entries[ENTRY]
        self.enterContext(patch.multiple(public, ARCHIVE_SHA256=entry.archive_sha256,
                                        PACKET_SHA256=entry.native_packet_sha256))
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True, research_catalog=self.catalog)
        self.headers = self.session(self.server)
        self.body = {'request_id': 'public-auto', 'question': QUESTION, 'authorization': native_body['authorization']}
        self.grant = {'max_http_gets': 1}

    def post(self, body):
        return self.request(self.server, '/api/local-workbench/research-start-library', 'POST', body, self.headers)

    def test_public_grant_is_optional_and_exactly_one(self):
        for grant in (None, [], {}, {'max_http_gets': 0}, {'max_http_gets': True}, {'max_http_gets': 2},
                      {'max_http_gets': 1, 'url': 'https://user-supplied.invalid'}):
            with self.subTest(grant=grant):
                status, reply = self.post({**self.body, 'public_intake': grant})
                self.assertEqual((status, reply['code']), (400, 'INVALID_REQUEST'))
        self.assertEqual(self.catalog.calls, [])
        description = self.request(self.server, '/api/local-workbench')[1]['research_start']
        self.assertIs(description['public_intake_enabled'], True)
        self.assertIs(description['library_entries'][0]['public_intake_enabled'], True)
        status, offline = self.post(self.body)
        self.assertEqual((status, offline['status']), (200, 'completed'))
        self.assertNotIn('public_acquisition', offline['library'])
        self.assertEqual(self.catalog.public_calls, [])

    def test_both_routes_save_and_validate_the_bound_receipt(self):
        for extra in ({}, {'entry_id': ENTRY}):
            body = {**self.body, 'request_id': 'public-explicit' if extra else 'public-auto', 'public_intake': self.grant, **extra}
            status, result = self.post(body)
            self.assertEqual((status, result['status']), (200, 'completed'))
            self.assertEqual(self.catalog.public_calls[-1][0], extra.get('entry_id'))
            self.assertEqual(result['library']['public_acquisition'], public._receipt('official_http'))
            self.assertEqual(self.post(body), (200, {**result, 'replayed': True}))
            saved = self.manager.research_start_record(body['request_id'])['intent']['library']
            self.assertEqual(saved['request'], body)
            tampered = copy.deepcopy(saved)
            resolved = tampered['resolution']
            resolved.pop('public_acquisition')
            resolved['resolution_sha256'] = fingerprint({key: value for key, value in resolved.items() if key != 'resolution_sha256'})
            with self.assertRaises(ResearchError) as rejected:
                library.validate_metadata(tampered, request_id=body['request_id'], question=QUESTION, selected=result['selection'])
            self.assertEqual(rejected.exception.code, 'EVIDENCE_CHANGED')
        self.assertEqual(len(self.catalog.public_calls), 2)

    def test_reserved_original_cannot_be_rebound_when_public_grant_is_omitted(self):
        body = {**self.body, 'public_intake': self.grant}
        intake = public.GovInfoPublicIntake(self.manager.root, request_id=body['request_id'], request_sha256=library._request(body))
        attempt = self.manager.root / 'govinfo-public-cache' / intake.request_key
        attempt.mkdir(mode=0o700, parents=True)
        public._record(attempt / 'intent.json', {**intake.intent, 'mode': 'official_http'})
        status, rejected = self.post(self.body)
        self.assertEqual((status, rejected['code']), (409, 'IDEMPOTENCY_CONFLICT'))
        self.assertEqual(self.catalog.calls, [])
