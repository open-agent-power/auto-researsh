from hashlib import sha256
import unittest

from autoresearch import govinfo_public_ingest as public, govinfo_volume_headings as volume


class VolumeHeadingTests(unittest.TestCase):
    def test_explicit_volume_and_single_section(self):
        cases = {
            "What is the original heading of § 9.23 in the 2025 GovInfo CFR Title 17 Volume 1?": "9.23",
            "What is the heading for 17 CFR § 1.13?": "1.13",
            "2025 年 CFR 第17篇第1卷第9.23条的原文标题是什么？": "9.23",
            "What is the heading for § 9.23?": None,
            "2024年版GovInfo CFR第17篇第1卷第30.6条的原文标题是什么？": None,
            "2025年版GovInfo CFR第17篇第1卷第30.6条的原文标题是什么？": "30.6",
            "What is the heading of 17 CFR § 9.23 in Part 4?": None,
            "What is the heading of 17 CFR § 9.23 and 9.24?": None,
            "What is the heading for § 9.23 in CFR Title 17 Volume 2?": None,
            "What is the heading of 17 CFR § 9.23(a)?": None,
            "What are the headings of 17 CFR § 9.23–9.26?": None,
            "What is the heading for § 9.23 or § 9.24 in Title 17?": None,
            "What is the 2021 heading for 17 CFR § 9.23?": None,
            "What is the heading of § 9.23 in Title 17 and Title 18?": None,
            "What is the binding interpretation of 17 CFR § 9.23?": None,
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(volume.requested_section(question), expected)

    def test_receipt_separates_full_archive_and_selected_projection(self):
        quote = "# § 9.23 Answering brief."
        cards, _ = volume._cards()
        receipt = {"schema_version": volume.SCHEMA, "entry_id": public.ENTRY_ID,
            "question": "What is the heading for 17 CFR § 9.23?",
            "heading_collection": {"count": 733, "section": "9.23", "raw_rank": 2},
            "reviewed_recipes": [{"uri": "oks://" + card.wiki_path, "card_sha256": card.sha256} for card in cards],
            "source": {"section": "9.23", "quote": quote, "uri": "oks://raw/cfr17s9p23.md",
                       "source_sha256": sha256((quote + "\n").encode()).hexdigest(),
                       "native_packet_sha256": public.PACKET_SHA256, "archive_url": public.URL,
                       "archive_sha256": public.ARCHIVE_SHA256}}
        self.assertTrue(volume.valid_selection(receipt))
        public.validate_receipt(public._receipt("catalog"), receipt)
        for field, wrong in [("section","3.47"), ("source_sha256", public.EXCERPT_SHA256),
                             ("uri","oks://raw/cfr17s9p24.md"), ("quote","# § 9.24 Something else.")]:
            with self.subTest(field=field):
                self.assertFalse(volume.valid_selection({**receipt, "source": {**receipt["source"], field: wrong}}))
        self.assertFalse(volume.valid_selection({**receipt, "reviewed_recipes": []}))
