"""Automatic native delivery stays bound to the saved stop and its original report."""
from contextlib import closing
import hashlib
import http.client
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_local_research_start as fixtures
import test_workbench_private_csv as csv_fixtures
from autoresearch import project_report, workbench_research_delivery as delivery
from autoresearch.contracts import ResearchError, fingerprint
from autoresearch.local_workbench import LocalWorkbench


class NativeResearchDeliveryTests(unittest.TestCase):
    setUp = fixtures.LocalResearchStartTests.setUp
    serve = fixtures.LocalResearchStartTests.serve
    request = fixtures.LocalResearchStartTests.request
    session = fixtures.LocalResearchStartTests.session
    capture = fixtures.LocalResearchStartTests.capture
    post = fixtures.LocalResearchStartTests.post
    body = fixtures.LocalResearchStartTests.body

    def read(self, path):
        with closing(http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)) as connection:
            connection.request('GET', path)
            response = connection.getresponse()
            return response.status, response.read()

    def archived(self, request_id):
        _, record = self.request(self.server, f'/api/local-workbench/research-start/{request_id}.json')
        return record

    def check_delivery(self, result, *, kind):
        view = result['delivery']
        self.assertEqual(view['kind'], kind)
        self.assertEqual(view['status'], 'available')
        self.assertFalse(view['resumable'])
        self.assertEqual(view['project_id'], result['project_id'])
        self.assertEqual(view['snapshot_ref'], result['batch']['snapshot_ref'])
        self.assertEqual(set(view['downloads']), {'report.pdf', 'report.md', 'report.json', 'input.json', 'research-result.json'})
        files = {}
        for name, path in view['downloads'].items():
            status, content = self.read(path)
            self.assertEqual(status, 200, content)
            self.assertEqual({'sha256': hashlib.sha256(content).hexdigest(), 'bytes': len(content)}, view['files'][name])
            files[name] = content
        self.assertTrue(files['report.pdf'].startswith(b'%PDF-'))
        self.assertEqual(json.loads(files['report.json'])['project_snapshot_ref'], view['snapshot_ref'])
        summary = json.loads(files['research-result.json'])
        self.assertEqual(summary['stop'], result['batch']['stop'])
        self.assertEqual(summary['snapshot_ref'], view['snapshot_ref'])
        self.assertFalse(summary['scientific_validation'])
        return files

    def test_authorized_native_start_produces_downloads_without_an_export_command(self):
        body = self.body()
        result = self.post('research-start', body)
        self.assertEqual(result['status'], 'completed')
        files = self.check_delivery(result, kind='action_limit')
        code, response = self.read('/api/project/report.pdf')
        self.assertEqual((code, response), (200, files['report.pdf']))
        _, state = self.request(self.server, '/api/project')
        self.assertEqual(state['budget'], result['batch']['budget'])
        self.assertEqual(state['snapshot_ref'], result['batch']['snapshot_ref'])
        self.assertEqual(self.archived(body['request_id'])['result'], result)
        with patch.object(project_report, 'export_report', side_effect=AssertionError('No new export')):
            self.assertEqual(self.post('research-start-resume', {'request_id': body['request_id']}), {**result, 'replayed': True})
            self.assertEqual(self.check_delivery(result, kind='action_limit'), files)

    def test_supplement_keeps_waiting_stage_report_and_publishes_the_exact_new_snapshot(self):
        body = self.body()
        evidence, body['evidence'] = body['evidence'], None
        waiting = self.post('research-start', body)
        old_files = self.check_delivery(waiting, kind='partial_waiting')
        self.assertEqual(waiting['batch']['stop']['code'], 'MISSING_EVIDENCE')
        missing_original = body['knowledge_scope']['source_sha256']
        stage = json.loads(old_files['report.json'])['research_stage']
        self.assertIn(missing_original, stage['remaining_questions'][0])
        self.assertIn(missing_original, old_files['report.md'].decode().split('\n---\n', 1)[0])
        followed = self.post('research-start-supply', {'request_id': 'supply', 'adaptive_request_id': body['request_id'], 'evidence': evidence})
        new_files = self.check_delivery(followed, kind='action_limit')
        self.assertEqual(waiting['project_id'], followed['project_id'])
        self.assertNotEqual(waiting['delivery']['snapshot_ref'], followed['delivery']['snapshot_ref'])
        self.assertEqual(followed['batch']['usage'], {'local_tool_calls': 0, 'evidence_reads': 1})
        self.assertEqual(self.check_delivery(waiting, kind='partial_waiting'), old_files)
        self.assertEqual(self.read('/api/project/report.pdf'), (200, new_files['report.pdf']))
        self.post('research-start', self.body('other'))
        for old in (waiting, followed):
            for url in old['delivery']['downloads'].values():
                status, _ = self.read(url)
                self.assertEqual(status, 404)

    def test_pending_report_owns_its_original_id_and_recovers_without_rerunning_study(self):
        body = self.body()
        with patch.object(project_report, 'export_report', side_effect=ResearchError('PDF_DEPENDENCY_REQUIRED', 'Injected renderer unavailable.')):
            first = self.post('research-start', body)
        self.assertEqual(first['status'], 'completed')
        self.assertEqual(first['delivery']['status'], 'needs_review')
        self.assertEqual(first['delivery']['failure_code'], 'PDF_DEPENDENCY_REQUIRED')
        self.assertEqual(set(first['delivery']['downloads']), {'research-result.json'})
        self.assertEqual(self.read(first['delivery']['downloads']['research-result.json'])[0], 200)
        pending = self.archived(body['request_id'])['delivery']
        self.post('report', pending['body'], code=409, error='IDEMPOTENCY_CONFLICT')
        project_before, _ = self.manager.binding()
        state = project_before.status()
        self.server = self.serve(local_workspace=LocalWorkbench(self.manager.root), allow_local_actions=True)
        self.headers = self.session(self.server)
        recovered = self.post('research-start-resume', {'request_id': body['request_id']})
        self.assertEqual(recovered['delivery']['report_request_id'], first['delivery']['report_request_id'])
        self.assertEqual(recovered['batch'], first['batch'])
        self.assertEqual(project_before.status(), state)
        self.check_delivery(recovered, kind='action_limit')

    def test_private_pearson_delivery_distinguishes_missing_column_and_completed_request(self):
        for request_id, field, kind, headline in (
                ("missing-pair", "flow_rate_ml_min", "partial_waiting", "等待补充资料，已保存阶段结果"),
                ("completed-pair", "mpg", "completed", "已核对登记的课题问题")):
            with self.subTest(request_id=request_id):
                body, _ = csv_fixtures.PrivateCSVTests.study(
                    self, f"Report Pearson correlation between `weight` and `{field}` in this table.", name=request_id)
                body["authorization"].update(max_fit_attempts=0, max_tool_calls=2,
                    allowed_methods=["data.tabular-quality-audit", "data.numeric-association"])
                result = self.post("research-start", body)
                files = self.check_delivery(result, kind=kind)
                cover = files["report.md"].decode().split("\n---\n", 1)[0]
                self.assertIn(headline, cover)
                stage = json.loads(files["report.json"])["research_stage"]
                conclusion = json.loads(files["research-result.json"])
                self.assertEqual((stage["request_id"], stage["kind"], stage["status"], stage["stop"], stage["result_sha256"]),
                                 (request_id, kind, result["status"], conclusion["stop"], hashlib.sha256(files["research-result.json"]).hexdigest()))
                self.assertEqual(result["batch"]["budget"]["fit_attempts_used"], 0)
                if kind == "partial_waiting":
                    missing = "The requested CSV column 'flow_rate_ml_min' is missing."
                    self.assertEqual(stage["remaining_questions"][0], missing)
                    self.assertEqual(conclusion["remaining_questions"][0], missing)
                    self.assertIn(r"column &#x27;flow\_rate\_ml\_min&#x27; is missing.", cover)
                    self.assertNotIn("有效配对", cover)
                else:
                    self.assertIn("有效配对 36 行，排除 0 行", cover)

    def test_prepared_but_unpublished_atomic_report_reuses_identical_manifest(self):
        body = self.body()
        original_rename = Path.rename

        def interrupt(path, target):
            if path.name == 'report' and path.parent.name.startswith('.pending-report-'):
                raise OSError('Stop after the manager saved the original manifest but before publication.')
            return original_rename(path, target)

        with patch.object(Path, 'rename', interrupt):
            first = self.post('research-start', body)
        self.assertEqual(first['delivery']['status'], 'needs_review')
        original = self.archived(body['request_id'])['delivery']
        with self.manager._connect(readonly=True) as con:
            export = self.manager._old(con, original['body'], fingerprint(original['body']))
        prepared = export['intent']['prepared_manifest_sha256']
        slot = self.manager.root / 'reports' / fingerprint(original['body'])
        self.assertFalse(slot.exists())
        self.assertEqual(first['batch']['usage'], {'local_tool_calls': 1, 'evidence_reads': 1})
        recovered = self.post('research-start-resume', {'request_id': body['request_id']})
        self.check_delivery(recovered, kind='action_limit')
        self.assertEqual(hashlib.sha256((slot / 'manifest.json').read_bytes()).hexdigest(), prepared)
        self.assertEqual(recovered['batch'], first['batch'])

    def test_report_bytes_changed_are_rejected_and_unauthorized_filenames_stay_outside(self):
        result = self.post('research-start', self.body())
        transfer = result['delivery']
        stored = self.archived(result['request_id'])['delivery']
        report = self.manager.root / 'reports' / fingerprint(stored['body']) / 'report.md'
        original = report.read_bytes()
        report.write_bytes(original + b' changed')
        code, error = self.read(transfer['downloads']['report.md'])
        self.assertEqual((code, json.loads(error)['code']), (409, 'EVIDENCE_CHANGED'))
        self.assertEqual(self.read(transfer['downloads']['report.md'].replace('report.md', 'manifest.json'))[0], 404)
        self.assertEqual(self.read(transfer['downloads']['research-result.json'])[0], 200)

    def test_private_answer_uses_frozen_conclusion_and_recovers_the_prepared_report(self):
        body, _ = csv_fixtures.PrivateCSVTests.study(self, 'Using weight and displacement to predict mpg, cross-validate a model; group by model_year.')
        rename = Path.rename

        def interrupt(path, target):
            if path.name == 'report' and path.parent.name.startswith('.pending-report-'):
                raise OSError('Stop before publishing the prepared cover.')
            return rename(path, target)

        with patch.object(Path, 'rename', interrupt):
            first = self.post('research-start', body)
        self.assertEqual(first['delivery']['status'], 'needs_review')
        original = self.archived(body['request_id'])['delivery']
        self.assertEqual(original['report_presentation'], 'research-answer-v1')
        with self.manager._connect(readonly=True) as con:
            export = self.manager._old(con, original['body'], fingerprint(original['body']))
        prepared = export['intent']['prepared_manifest_sha256']
        project, _ = self.manager.binding()
        state = project.status()
        recovered = self.post('research-start-resume', {'request_id': body['request_id']})
        files = self.check_delivery(recovered, kind='checkpoint')
        self.assertEqual(project.status(), state)
        self.assertEqual(recovered['batch'], first['batch'])
        self.assertEqual(recovered['delivery']['report_request_id'], first['delivery']['report_request_id'])
        slot = self.manager.root / 'reports' / fingerprint(original['body'])
        self.assertEqual(hashlib.sha256((slot / 'manifest.json').read_bytes()).hexdigest(), prepared)
        conclusion = json.loads(files['research-result.json'])
        self.assertEqual(conclusion['outcome'], first['batch']['outcome'])
        cover = files['report.md'].decode().split('\n---\n', 1)[0]
        self.assertTrue(cover.startswith('# 研究答案\n'))
        self.assertIn('项目内成果，含私密资料', cover)
        group = conclusion['outcome']['checks']['group_cv']
        self.assertIn(f"留组验证的平均绝对误差（MAE）为 {group['candidate_mae']:.9g}", cover)
        self.assertIn(f"可比较 {group['n']} 行，排除 {group['excluded']} 行", cover)
        self.assertIn(original['conclusion']['sha256'], cover)
        report = json.loads(files['report.json'])
        self.assertEqual(report.pop('snapshot_sha256'), fingerprint(report))
        manual = self.post('report', {'request_id': 'manual-proof', 'project_id': state['id'],
                                      'expected_state_version': state['state_version']})
        self.assertEqual(manual['status'], 'exported')
        code, raw = self.read('/api/project/report.json')
        self.assertEqual(code, 200)
        manual_report = json.loads(raw)
        self.assertEqual(manual_report.pop('snapshot_sha256'), fingerprint(manual_report))
        stage = report.pop('research_stage')
        self.assertEqual(stage['result_sha256'], original['conclusion']['sha256'])
        self.assertEqual(manual_report, report)
        self.assertFalse(self.read('/api/project/report.md')[1].decode().startswith('# 研究答案\n'))

    def test_historical_native_start_without_enrollment_stays_readable_and_does_not_auto_export(self):
        with patch.object(delivery, 'enroll', return_value=None):
            first = self.post('research-start', self.body())
        self.assertNotIn('delivery', first)
        self.assertEqual(self.archived(first['request_id'])['result'], first)
        self.assertEqual(self.post('research-start-resume', {'request_id': first['request_id']}), {**first, 'replayed': True})
        self.assertFalse((self.manager.root / 'reports').exists())


if __name__ == '__main__':
    unittest.main()
