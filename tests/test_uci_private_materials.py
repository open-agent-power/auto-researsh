from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from autoresearch import project_private_oks as private, tabular_quality_adapter as tabular, uci_auto_mpg as uci
from autoresearch import workbench_research_library as library
from autoresearch.contracts import ResearchError, fingerprint


class UciPrivateMaterialsTests(TestCase):
    def test_official_binding_and_private_selection_are_checked_separately(self):
        packet, names = b"official captured packet", b"official names fixture"
        self.enterContext(patch.multiple(uci, PACKET_SHA256=sha256(packet).hexdigest(), NAMES_SHA256=sha256(names).hexdigest()))
        question = "Cross-validate a Ridge model for UCI Auto MPG using displacement and weight."
        request = {"request_id": "uci-original", "question": question, "entry_id": uci.ENTRY_ID, "authorization": {}}
        public = {**request, **uci.materials(packet, names)}
        public.pop("entry_id")
        reviewed = [{"recipe_id": recipe, "rank": rank, "uri": f"oks://wiki/prediction/strategies/{recipe}.md",
                     "card_sha256": sha256(uci.card_bytes(recipe)).hexdigest()} for rank, recipe in enumerate(uci.RECIPES, 1)]
        ready = {"schema_version": uci.SCHEMA, "entry_id": uci.ENTRY_ID, "question": question,
                 "oks_version": "oks 0.6.23", "lookup_limit_per_channel": 4, "lookup_count": 1, "status": "ready",
                 "reviewed_recipes": reviewed, "source": uci.source_reference("oks://" + uci.RAW_REFERENCE_PATH)}
        resolution = {**ready, "resolution_sha256": fingerprint(ready)}
        selected = {"method_id": tabular.TOOL_ID, "source_sha256": uci.PACKET_SHA256, "source_snapshot_sha256": uci.SOURCE_SNAPSHOT,
                    "prediction_experiment": {"resource": {"id": uci.RIDGE_RECIPE},
                                              "training": {"feature_columns": list(uci.FEATURES), "split_group_columns": list(uci.GROUPS)}}}
        metadata = {"request": request, "request_sha256": library._request(request), "resolution": resolution}
        library.validate_metadata(metadata, request_id=request["request_id"], question=question, selected=selected)
        library.check_original(public, metadata)

        attachment = private.parse_attachment({"file_name": "note.txt", "bytes_base64": b64encode(b"A project note.\n").decode(),
                                               "locator": {"kind": "text_lines", "value": "1"}})
        digests = {name: "a" * 64 for name in private._FILES}
        digests[private.ORIGINAL] = attachment.summary()["sha256"]
        digests[private.EXCERPT] = attachment.summary()["selection_sha256"]
        receipt = {**attachment.summary(), "scope": "project_private", "source_id": private.SOURCE_ID,
                   "oks_version": "oks 0.6.23", "lookup_count": 1, "uri": "oks://" + private.EXCERPT,
                   "bundle_sha256": digests[private.BUNDLE], "file_sha256s": digests}
        combined_meta = {**metadata, "request_sha256": library._request({**request, "project_private": attachment.wire()}),
                         "private_source": {**receipt, "receipt_sha256": fingerprint(receipt)}}
        library.validate_metadata(combined_meta, request_id=request["request_id"], question=question, selected=selected)
        combined = deepcopy(public)
        combined["knowledge_scope"] = None
        source, selection = attachment.evidence()
        combined["evidence"]["sources"].append(source)
        combined["evidence"]["selections"].append(selection)
        library.check_original(combined, combined_meta)

        changes = (
            ("packet_base64", lambda body: body["source"].update(packet_base64="YWx0ZXJlZA==")),
            ("official_bytes", lambda body: body["evidence"]["sources"][0].update(bytes_base64="YWx0ZXJlZA==")),
            ("official_locator", lambda body: body["evidence"]["selections"][0].update(locator={"kind": "text_lines", "value": "1"})),
            ("private_bytes", lambda body: body["evidence"]["sources"][1].update(bytes_base64="YWx0ZXJlZA==")),
            ("private_locator", lambda body: body["evidence"]["selections"][1].update(locator={"kind": "text_lines", "value": "2"})),
            ("different_source_scope", lambda body: body.update(knowledge_scope=public["knowledge_scope"])),
        )
        for field, change in changes:
            with self.subTest(field=field):
                different = deepcopy(combined)
                change(different)
                with self.assertRaises(ResearchError) as rejected:
                    library.check_original(different, combined_meta)
                self.assertEqual(rejected.exception.code, "EVIDENCE_CHANGED")
