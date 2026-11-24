"""Opt-in library start recovers the original public request and native action."""

from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import copy
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

import test_local_research_start as start_fixtures
from autoresearch import workbench_research_start as native
from autoresearch import project_private_oks as private
from autoresearch.contracts import ResearchError, fingerprint
from autoresearch.local_workbench import LocalWorkbench
from autoresearch.oks_source_entry import GovInfoEntry, Resolution


ENTRY = "govinfo-title17-19-01"
QUESTION = "Does § 19.01 carry a Reserved heading in Title 17 of the 2025 annual archive?"
QUOTE = "# § 19.01 [Reserved]"
URL = "https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml"
LOCATOR = {"kind": "text_lines", "value": "1"}


class CatalogStub:
    def __init__(self, native_body):
        raw = (QUOTE + "\n").encode()
        body = copy.deepcopy(native_body)
        source = {**body["evidence"]["sources"][0], "id": ENTRY, "url": URL, "bytes_base64": b64encode(raw).decode()}
        selection = {**body["evidence"]["selections"][0], "source_id": ENTRY, "locator": LOCATOR}
        body["evidence"] = {"sources": [source], "selections": [selection], "remaining_questions": []}
        body["knowledge_scope"] = {"document_id": None, "source_sha256": sha256(raw).hexdigest()}
        self.materials = {name: body[name] for name in ("source", "evidence", "knowledge_scope")}
        self.entries = {ENTRY: GovInfoEntry(2025, 17, 1, "19.01", "archive.xml", "a" * 64,
                                          "raw/section.md", sha256(raw).hexdigest(), "packet.json", body["source"]["sha256"], ())}
        self.calls = []

    def resolve(self, *, entry_id, question, project_private=False):
        self.calls.append((entry_id, question))
        common = {"schema_version": "local-oks-source-resolution-v1", "entry_id": entry_id, "question": question,
                  "oks_version": "oks 0.6.23", "lookup_limit_per_channel": 4, "lookup_count": 1}
        if entry_id != ENTRY or question != QUESTION:
            return Resolution({**common, "status": "waiting", "code": "OKS_QUESTION_SCOPE_MISMATCH", "lookup_count": 0})
        source_digest = self.materials["knowledge_scope"]["source_sha256"]
        source = {"section": "19.01", "archive_url": URL, "archive_sha256": "a" * 64, "quote": QUOTE,
                  "source_sha256": source_digest, "native_packet_sha256": self.materials["source"]["sha256"],
                  "uri": "oks://raw/section.md", "locator": LOCATOR}
        refs = [{"recipe_id": key, "uri": f"oks://wiki/legal/strategies/{key}.md", "card_sha256": "b" * 64, "rank": index}
                for index, key in enumerate(("tabular-quality-audit", "cited-document-source-review"), 1)]
        ready = {**common, "status": "ready", "source": source, "reviewed_recipes": refs}
        return Resolution({**ready, "resolution_sha256": fingerprint(ready)}, self.materials)


class LocalResearchLibraryTests(unittest.TestCase):
    serve = start_fixtures.LocalResearchStartTests.serve
    request = start_fixtures.LocalResearchStartTests.request
    session = start_fixtures.LocalResearchStartTests.session
    capture = start_fixtures.LocalResearchStartTests.capture

    def setUp(self):
        self.manager = LocalWorkbench(Path(self.enterContext(tempfile.TemporaryDirectory())) / "workbench")
        body = start_fixtures.LocalResearchStartTests.body(self)
        self.catalog = CatalogStub(body)
        self.body = {"request_id": "one-library-start", "question": QUESTION, "entry_id": ENTRY,
                     "authorization": body["authorization"]}
        self.use_server(self.catalog)

    def use_server(self, catalog):
        self.server = self.serve(local_workspace=self.manager, allow_local_actions=True, research_catalog=catalog)
        self.headers = self.session(self.server)

    def post(self, command, body):
        return self.request(self.server, "/api/local-workbench/" + command, "POST", body, self.headers)

    def get(self, suffix):
        return self.request(self.server, "/api/local-workbench" + suffix)

    def start(self, **changes):
        return self.post("research-start-library", {**self.body, **changes})

    def test_private_attachment_reuses_public_read_and_stays_in_the_original_project(self):
        original = b"AwayFromTheSelectedLines\r\nReserved sect. 19.01 operator note.\r\n"
        wire = {"file_name": "private.txt", "bytes_base64": b64encode(original).decode(),
                "locator": {"kind": "text_lines", "value": "2"}}
        attachment = private.parse_attachment(wire)
        files = {name: b"test fixture" for name in private._FILES}
        files.update({private.ORIGINAL: original, private.EXCERPT: attachment.excerpt})
        hashes = {name: sha256(raw).hexdigest() for name, raw in files.items()}
        receipt = {**attachment.summary(), "scope": "project_private", "source_id": private.SOURCE_ID,
                   "oks_version": "oks 0.6.23", "lookup_count": 1, "uri": "oks://" + private.EXCERPT,
                   "bundle_sha256": hashes[private.BUNDLE], "file_sha256s": hashes}
        capture = private.Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, files)
        with patch.object(private, "capture", return_value=capture) as lookup:
            status, result = self.start(project_private=wire)
            self.assertEqual((status, result["status"]), (200, "completed"))
            self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 1})
            self.assertIsNone(result["batch"]["comparison_sha256"])
            self.assertEqual(result["private_source"], capture.receipt)
            self.assertEqual(self.start(project_private=wire), (200, {**result, "replayed": True}))
            status, changed = self.start(project_private={**wire, "locator": {"kind": "text_lines", "value": "1"}})
            self.assertEqual((status, changed["code"]), (409, "IDEMPOTENCY_CONFLICT"))
            lookup.assert_called_once_with(self.catalog, attachment, QUESTION)
        self.use_server(None)
        self.assertEqual(self.post("research-start-resume", {"request_id": self.body["request_id"]}),
                         (200, {**result, "replayed": True}))
        project, _ = self.manager.binding()
        state = project.status()
        batch = result["batch_request_id"]
        action = result["batch"]["steps"][1]["parent"]["result"]["child"]["id"]
        paths = ["/research-start/one-library-start.json", f"/recipe-batch/{batch}.json", f"/recipe-batch/{batch}/artifacts/{action}.json"]
        _, start = self.get(paths[0])
        self.assertEqual(start["intent"]["library"]["request"], self.body)
        self.assertNotIn(wire["bytes_base64"], str(start))
        _, artifact = self.get(paths[2])
        selections = artifact["tool_result"]["result"]["selections"]
        self.assertEqual([(item["source"]["id"], item["extraction"]["text"]) for item in selections],
                         [(ENTRY, QUOTE + "\n"), (private.SOURCE_ID, attachment.excerpt.decode())])
        status, refused = self.post("research-start-compare", {"request_id": "private-companion", "adaptive_request_id": self.body["request_id"]})
        self.assertEqual((status, refused["code"]), (400, "PROJECT_PRIVATE_SCOPE"))
        original_path = f"/api/local-workbench/recipe-batch/{batch}/originals/{action}/{private.SOURCE_ID}"
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
            client.request("GET", original_path)
            response = client.getresponse()
            self.assertEqual((response.status, response.read()), (200, original))
        create = start_fixtures.fixtures.LocalWorkbenchHTTPTests.input_body(self)
        self.assertEqual(self.post("create", create)[0], 200)
        overview = self.get("")[1]
        self.assertNotIn(attachment.excerpt.decode().strip(), str(overview))
        self.assertNotIn(self.body["question"], str(overview))
        self.assertFalse(any(item["project_id"] == project.status()["id"] for item in overview["recipe_batches"]))
        self.assertIn(project.status()["id"], {item["id"] for item in overview["projects"]})
        for path in paths:
            with self.subTest(path=path):
                status, unavailable = self.get(path)
                self.assertEqual((status, unavailable["code"]), (404, "ARTIFACT_NOT_FOUND"))
        self.assertEqual(self.request(self.server, original_path)[0], 404)
        self.assertEqual(self.post("research-start-resume", {"request_id": self.body["request_id"]})[1]["code"], "ARTIFACT_NOT_FOUND")
        self.assertEqual(self.post("select", {"request_id": "select-private-again", "project_id": result["project_id"]})[0], 200)
        self.assertEqual(project.status(), state)

    def test_private_no_match_waits_before_project_acceptance(self):
        wire = {"file_name": "private.txt", "bytes_base64": b64encode(b"Unrelated source before any action.\n").decode(), "locator": LOCATOR}
        before = self.manager.describe()
        with patch.object(private, "capture", side_effect=ResearchError("PROJECT_PRIVATE_NO_MATCH", "No exact private hit")):
            status, result = self.start(project_private=wire)
        self.assertEqual((status, result["status"], result["project_id"], result["preflight_rejected"]), (200, "waiting", None, True))
        self.assertEqual(result["private_source"], {"scope": "project_private", "status": "waiting", "code": "PROJECT_PRIVATE_NO_MATCH"})
        self.assertEqual(self.manager.describe(), before)

    def test_library_metadata_and_accepted_replay(self):
        description = self.get("")[1]["research_start"]["library_entries"]
        self.assertEqual([item["entry_id"] for item in description], [ENTRY])
        self.assertNotIn("archive_path", str(description))
        status, result = self.start()
        self.assertEqual(status, 200, result)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["batch"]["usage"], {"local_tool_calls": 1, "evidence_reads": 1})
        self.assertEqual(result["library"]["source"]["quote"], QUOTE)
        record = self.get("/research-start/one-library-start.json")[1]
        self.assertEqual(record["intent"]["library"]["request"], self.body)
        self.assertEqual(record["result"], result)
        self.assertNotIn("packet_base64", str(record))
        self.assertNotIn("raw_recall", str(record))
        self.assertEqual(self.start(), (200, {**result, "replayed": True}))
        changed = {**self.body["authorization"], "max_actions": 1}
        status, error = self.start(authorization=changed)
        self.assertEqual((status, error["code"]), (409, "IDEMPOTENCY_CONFLICT"))
        status, error = self.post("research-start", native.original_body(self.manager, record))
        self.assertEqual((status, error["code"]), (409, "IDEMPOTENCY_CONFLICT"))
        self.assertEqual(self.catalog.calls, [(ENTRY, QUESTION)])

    def test_topic_only_request_replays_the_frozen_automatic_selection(self):
        body = {key: value for key, value in self.body.items() if key != "entry_id"}
        resolved = self.catalog.resolve(entry_id=ENTRY, question=QUESTION)
        with patch.object(self.catalog, "resolve", return_value=resolved) as lookup:
            status, result = self.post("research-start-library", body)
            self.assertEqual(status, 200, result)
            self.assertEqual(result["library"]["entry_id"], ENTRY)
            lookup.assert_called_once_with(question=QUESTION, allowed_entry_ids={ENTRY})
        self.use_server(None)
        self.assertEqual(self.post("research-start-library", body), (200, {**result, "replayed": True}))
        self.assertEqual(self.start()[1]["code"], "IDEMPOTENCY_CONFLICT")

    def test_retained_topic_retries_current_revision_only_with_the_original_grant(self):
        body = {key: value for key, value in self.body.items() if key != "entry_id"}
        body["retain_waiting"] = True
        ready = self.catalog.resolve(entry_id=ENTRY, question=QUESTION)
        missing = Resolution({**ready.receipt, "status": "waiting", "code": "OKS_SOURCE_MISSING"})
        route = "/research-start/one-library-start.json"
        with patch.object(self.catalog, "resolve", side_effect=[missing, ready]) as lookup:
            status, waiting = self.post("research-start-library", body)
            self.assertEqual((status, waiting["status"], waiting["project_id"]), (200, "waiting", None))
            saved = waiting["topic_intake"]
            self.assertEqual(saved["lookup_revision"], 1)
            self.assertEqual(saved["usage"], {"oks_lookups": 1, "unconfirmed_searches": 0, "official_http_gets": 0,
                                             "local_tool_calls": 0, "evidence_reads": 0, "fit_attempts": 0})
            self.assertEqual(self.post("research-start-library", body), (200, {**waiting, "replayed": True}))
            self.assertEqual(self.get(route)[1]["result"]["topic_intake"], saved)
            self.assertNotIn(QUESTION, str(self.manager.describe()))
            changed = {**body, "authorization": {**body["authorization"], "max_tool_calls": 3}}
            self.assertEqual(self.post("research-start-library", changed)[1]["code"], "IDEMPOTENCY_CONFLICT")
            self.assertEqual(self.start()[1]["code"], "IDEMPOTENCY_CONFLICT")
            self.assertEqual(lookup.call_count, 1)
            self.manager = LocalWorkbench(self.manager.root)
            self.use_server(self.catalog)
            resume = {"request_id": body["request_id"], "lookup_revision": 1}
            status, completed = self.post("research-start-resume", resume)
            self.assertEqual((status, completed["status"]), (200, "completed"))
            self.assertEqual(completed["topic_intake"]["authorization"], body["authorization"])
            self.assertEqual(completed["topic_intake"]["usage"], {"oks_lookups": 2, "unconfirmed_searches": 0, "official_http_gets": 0,
                                                "local_tool_calls": 1, "evidence_reads": 1, "fit_attempts": 0})
            self.assertEqual(self.post("research-start-resume", resume), (200, {**completed, "replayed": True}))
            self.assertEqual(lookup.call_count, 2)
        self.use_server(None)
        self.assertEqual(self.post("research-start-resume", {"request_id": body["request_id"]}),
                         (200, {**completed, "replayed": True}))

    def test_retained_topic_rejects_network_and_attachment_modes_and_preserves_unconfirmed_lookup(self):
        body = {key: value for key, value in self.body.items() if key != "entry_id"}
        body["retain_waiting"] = True
        route = "/research-start/one-library-start.json"
        with patch.object(self.catalog, "resolve", side_effect=RuntimeError("interrupted local recall")) as lookup:
            for extra in ({"public_intake": {"max_http_gets": 1}}, {"project_private": {}}, {"entry_id": ENTRY}):
                status, error = self.post("research-start-library", {**body, **extra})
                self.assertEqual((status, error["code"]), (400, "INVALID_REQUEST"))
            self.assertEqual(self.get(route)[0], 404)
            self.assertEqual(self.post("research-start-library", body)[0], 500)
            status, record = self.get(route)
            self.assertEqual((status, record["status"]), (200, "waiting"))
            saved = record["result"]["topic_intake"]
            self.assertEqual((saved["lookup_revision"], saved["usage"]["unconfirmed_searches"], saved["usage"]["oks_lookups"]), (1, 1, 0))
            self.assertEqual(self.post("research-start-library", body)[1]["topic_intake"], saved)
            self.assertEqual(self.post("research-start-resume", {"request_id": body["request_id"], "lookup_revision": 0})[1]["topic_intake"], saved)
            self.assertEqual(lookup.call_count, 1)

    def test_fixed_companion_uses_the_frozen_original_without_another_lookup(self):
        grant = {**self.body["authorization"], "max_tool_calls": 2,
                 "allowed_methods": [*self.body["authorization"]["allowed_methods"], "data.grouped-quality-profile"]}
        _, adaptive = self.start(authorization=grant)
        code, fixed = self.post("research-start-compare", {"request_id": "fixed-library-study", "adaptive_request_id": self.body["request_id"]})
        self.assertEqual((code, fixed["status"]), (200, "completed"))
        self.assertEqual((adaptive["authorization"], adaptive["batch"]["comparison_sha256"]),
                         (fixed["authorization"], fixed["batch"]["comparison_sha256"]))
        self.assertEqual(fixed["batch"]["usage"], {"local_tool_calls": 2, "evidence_reads": 0})
        self.assertEqual(self.catalog.calls, [(ENTRY, QUESTION)])

    def test_changed_saved_intake_is_reported_as_a_recovery_conflict(self):
        with patch.object(self.manager, "_run_batch", side_effect=RuntimeError("Interrupted before dispatch")):
            self.assertEqual(self.start()[0], 500)
        path = "/research-start/one-library-start.json"
        status, pending = self.get(path)
        self.assertEqual((status, pending["status"]), (200, "incomplete"))
        frozen = self.manager.root / "inputs" / pending["intent"]["request_sha256"] / "start-request.json"
        original = frozen.read_bytes()
        with self.manager._writer():
            frozen.write_bytes(original[:-1])
        try:
            for status, result in (self.get(path), self.post("research-start-resume", {"request_id": self.body["request_id"]})):
                self.assertEqual((status, result["code"]), (409, "EVIDENCE_CHANGED"))
            self.assertFalse(self.manager.binding()[0].status()["actions"])
        finally:
            frozen.write_bytes(original)
        self.assertEqual(self.get(path), (200, pending))
        self.assertEqual(self.post("research-start-resume", {"request_id": self.body["request_id"]})[1]["status"], "completed")
        self.assertEqual(self.catalog.calls, [(ENTRY, QUESTION)])

    def test_wait_and_invalid_grant_do_not_accept_any_command(self):
        status, result = self.start(question=QUESTION.replace("19.01", "19.02"))
        self.assertEqual((status, result["status"], result["project_id"]), (200, "waiting", None))
        self.assertTrue(result["preflight_rejected"])
        self.assertEqual(self.get("/research-start/one-library-start.json")[0], 404)
        status, error = self.start(authorization={**self.body["authorization"], "max_evidence_reads": 0})
        self.assertEqual((status, error["code"]), (400, "METHOD_NOT_AUTHORIZED"))
        self.assertEqual(len(self.catalog.calls), 1)
        self.assertEqual(self.manager.describe()["projects"], [])
        self.assertFalse((self.manager.root / "inputs").exists())
        self.assertEqual(self.start()[1]["status"], "completed")

    def test_reserved_internal_id_stops_before_a_catalog_lookup(self):
        reserved = "research-start-batch-" + "a" * 32
        with self.manager._writer(), self.manager._connect() as con:
            native.reserve_batch(con, "original-start", reserved)
        status, error = self.start(request_id=reserved)
        self.assertEqual((status, error["code"], error["preflight_rejected"]), (409, "IDEMPOTENCY_CONFLICT", True))
        self.assertEqual(self.catalog.calls, [])
        self.assertEqual(self.manager.describe()["projects"], [])

    def test_frozen_request_resumes_after_crash_and_catalog_removal(self):
        with patch.object(native, "_project_for_intent", side_effect=RuntimeError("Interrupted before project publication")):
            self.assertEqual(self.start()[0], 500)
        code, saved = self.get("/research-start/one-library-start.json")
        self.assertEqual((code, saved["status"], saved["intent"]["project_id"]), (200, "preparing", None))
        original = native.original_body(self.manager, saved)
        self.assertEqual(original["authorization"], self.body["authorization"])
        self.manager = LocalWorkbench(self.manager.root)
        self.use_server(None)
        self.assertEqual(self.get("")[1]["research_start"]["library_entries"], [])
        code, replay = self.post("research-start-resume", {"request_id": self.body["request_id"]})
        self.assertEqual((code, replay["status"], replay["replayed"]), (200, "completed", True))
        self.assertEqual(replay["library"], saved["intent"]["library"]["resolution"])
        self.assertEqual(self.start(), (200, replay))
        disabled, error = self.start(request_id="a-new-library-id")
        self.assertEqual((disabled, error["code"]), (405, "RESEARCH_LIBRARY_DISABLED"))
        self.assertEqual(self.catalog.calls, [(ENTRY, QUESTION)])
        self.assertEqual(len(self.manager.describe()["projects"]), 1)

    def test_reserved_native_child_id_stops_before_catalog_lookup(self):
        child_id = "research-start-batch-" + "7" * 32
        with self.manager._writer(), self.manager._connect() as con:
            native.reserve_batch(con, "unpublished-original", child_id)
        status, error = self.start(request_id=child_id)
        self.assertEqual((status, error["code"]), (409, "IDEMPOTENCY_CONFLICT"))
        self.assertEqual(self.catalog.calls, [])
        self.assertEqual(self.manager.describe()["projects"], [])

    def test_duplicate_before_acceptance_cannot_repeat_lookup(self):
        entered, release = Event(), Event()
        original = self.catalog.resolve

        def delayed(**kwargs):
            entered.set()
            if not release.wait(10):
                raise RuntimeError("Test did not release active lookup")
            return original(**kwargs)

        with patch.object(self.catalog, "resolve", side_effect=delayed) as resolver, ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.start)
            try:
                self.assertTrue(entered.wait(5))
                code, error = self.start()
                self.assertEqual((code, error["code"]), (409, "PROJECT_BUSY"))
            finally:
                release.set()
            initial = first.result(timeout=15)
            self.assertEqual(initial[0], 200)
            self.assertEqual(self.start(), (200, {**initial[1], "replayed": True}))
            self.assertEqual(resolver.call_count, 1)
