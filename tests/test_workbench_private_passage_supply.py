"""An ambiguous or missing private passage can be resolved without replacing its original grant."""
from base64 import b64encode
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

import test_local_research_library as fixture
from autoresearch import project_private_oks as private, workbench_research_supply as supply


class PrivatePassageSupplyTests(unittest.TestCase):
    setUp = fixture.LocalResearchLibraryTests.setUp
    use_server = fixture.LocalResearchLibraryTests.use_server
    serve = fixture.LocalResearchLibraryTests.serve
    request = fixture.LocalResearchLibraryTests.request
    session = fixture.LocalResearchLibraryTests.session
    capture = fixture.LocalResearchLibraryTests.capture
    post = fixture.LocalResearchLibraryTests.post
    get = fixture.LocalResearchLibraryTests.get
    start = fixture.LocalResearchLibraryTests.start

    def waiting(self, reads=2, documents=None):
        raw = '\ufeffEquipment checkout.\r\n第二行\u2028原文。\n'.encode()
        self.catalog._check_executable = lambda: None
        self.catalog.executable = 'fixture-oks'
        empty = {'schema_version': 'recall-response/v1', 'query': fixture.QUESTION, 'goal': {'mode': 'none'},
                 'limit': 4, 'episodic': [], 'knowledge': []}
        with patch.object(private.oks, '_bounded_command', return_value=json.dumps(empty).encode()):
            status, parent = self.start(authorization={**self.body['authorization'], 'max_actions': 4, 'max_evidence_reads': reads},
                                        project_private=({'documents': documents} if documents else
                                                         {'file_name': 'project.md', 'bytes_base64': b64encode(raw).decode()}))
        self.assertEqual(status, 200, parent)
        self.assertEqual(parent['batch']['stop']['code'], 'PROJECT_PRIVATE_NO_MATCH')
        self.assertEqual(parent['batch']['usage'], {'evidence_reads': 1, 'local_tool_calls': 1})
        self.assertEqual(parent['status'], 'waiting')
        return parent, {'request_id': 'identify-lines', 'adaptive_request_id': parent['request_id'],
                        'source_sha256': sha256(raw).hexdigest(), 'locator': {'kind': 'text_lines', 'value': '2'}}

    def test_rejects_wrong_original_and_range_before_acceptance_then_uses_remaining_budget(self):
        parent, body = self.waiting()
        for extra, expected in (({'locator': {'kind': 'text_lines', 'value': '4'}}, 'INVALID_LOCATOR'),
                                ({'source_sha256': '0' * 64}, 'EVIDENCE_CHANGED'),
                                ({'authorization': {'max_actions': 9}}, 'INVALID_REQUEST')):
            with self.subTest(expected=expected):
                status, rejected = self.post('research-start-passages', {**body, **extra})
                self.assertEqual((status, rejected['code'], rejected['preflight_rejected']), (400, expected, True))
                self.assertEqual(self.get('/research-start-supply/identify-lines.json')[0], 404)
        status, result = self.post('research-start-passages', body)
        self.assertEqual(status, 200, result)
        self.assertEqual(result['batch']['usage'], {'evidence_reads': 1, 'local_tool_calls': 0})
        self.assertEqual(result['private_passage']['selection_sha256'], sha256('第二行\u2028原文。\n'.encode()).hexdigest())
        self.assertEqual(result['project_id'], parent['project_id'])
        self.assertEqual([s['method_id'] for s in result['batch']['steps']], ['research.source-selection'])
        self.assertEqual(result['batch']['budget']['evidence_reads_used'], 2)
        self.assertEqual(result['delivery']['status'], 'available')
        self.assertEqual(len(result['delivery']['downloads']), 5)
        original_ids = {s['parent']['result']['child']['id'] for s in parent['batch']['steps']}
        self.assertTrue(original_ids <= set(result['batch']['outcome']['action_ids']))
        project, _ = self.manager.binding()
        state = project.status()
        self.assertEqual(self.post('research-start-passages-resume', {'request_id': body['request_id']}),
                         (200, {**result, 'replayed': True}))
        self.assertEqual(self.get('/research-start/' + parent['request_id'] + '.json')[1]['passage_supply_request_id'], body['request_id'])
        self.assertEqual(self.post('research-start-passages', {**body, 'request_id': 'new-slot'})[1]['code'], 'SUPPLY_ALREADY_ACCEPTED')
        self.assertEqual(project.status(), state)

    def test_collection_needs_manifest_and_one_member_identity_without_reupload(self):
        notes = {'shipping.md': b'Shipment plan.\r\n', 'ledger.txt': b'Frozen account note.\n'}
        documents = [{'file_name': name, 'bytes_base64': b64encode(raw).decode()} for name, raw in notes.items()]
        parent, request = self.waiting(documents=documents)
        selected = sha256(notes['ledger.txt']).hexdigest()
        body = {**request, 'source_sha256': parent['private_source']['manifest_sha256'], 'locator': {'kind': 'text_lines', 'value': '1'}}
        for extra in ({}, {'document_sha256': '0' * 64}, {'source_sha256': selected, 'document_sha256': selected}):
            status, rejected = self.post('research-start-passages', {**body, **extra})
            self.assertEqual(status, 400, rejected)
            self.assertTrue(rejected['preflight_rejected'])
        status, child = self.post('research-start-passages', {**body, 'document_sha256': selected})
        self.assertEqual(status, 200, child)
        self.assertEqual(child['project_id'], parent['project_id'])
        self.assertEqual(child['expected_source_sha256'], body['source_sha256'])
        self.assertEqual(child['private_passage']['sha256'], selected)
        self.assertEqual(child['private_passage']['file_name'], 'ledger.txt')
        self.assertEqual(child['delivery']['status'], 'available')
        self.assertEqual(self.get('/research-start/' + parent['request_id'] + '.json')[1]['passage_supply_request_id'], request['request_id'])

    def test_original_budget_exhaustion_cannot_be_reauthorized_in_child(self):
        _, body = self.waiting(reads=1)
        self.assertEqual(self.post('research-start-passages', body)[1]['code'], 'SUPPLY_NOT_AVAILABLE')
        self.assertEqual(self.get('/research-start-supply/identify-lines.json')[0], 404)

    def test_resuming_after_committed_source_step_does_not_repeat_it(self):
        _, body = self.waiting()
        save = supply._save

        def drop_after_action(manager, con, record):
            if record['status'] == 'completed':
                raise RuntimeError('test interruption after the completed source action')
            return save(manager, con, record)

        with patch.object(supply, '_save', drop_after_action):
            self.assertEqual(self.post('research-start-passages', body)[0], 500)
        project, _ = self.manager.binding()
        state = project.status()
        self.assertEqual(state['budget']['evidence_reads_used'], 2)
        status, child = self.post('research-start-passages-resume', {'request_id': body['request_id']})
        self.assertEqual(status, 200, child)
        self.assertTrue(child['replayed'])
        self.assertEqual(project.status(), state)
