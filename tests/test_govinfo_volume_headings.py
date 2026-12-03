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

    def test_heading_wording_requires_a_bounded_title_question(self):
        clean = 'Which section in the 2025 GovInfo CFR Title 17 Volume 1 has the heading “Answering brief”?'
        self.assertEqual(volume.requested_heading(clean), "answering brief")
        self.assertEqual(volume.requested_heading('在2025年版GovInfo CFR第17篇第1卷中，哪一条的标题提到“risk management”？'), "risk management")
        for wrong in [clean.replace("2025", "2023"), clean.replace("Volume 1", "Volume 2"),
                      clean.replace("Which section", "Which obligations"), clean + " Does it apply?",
                      "Which section in 17 CFR is titled Requirements and who is exempt?",
                      "Which section in 17 CFR is titled Reporting and when must firms file?"]:
            with self.subTest(question=wrong):
                self.assertIsNone(volume.requested_heading(wrong))
        source = {"1.2": b"# x y Definitions.", "1.3": b"# x y Definitions.", "1.4": b"# x y Renewable energy measurement."}
        self.assertEqual(volume._matching_headings("definitions", source, rule="exact"), ["1.2", "1.3"])
        self.assertEqual(volume._matching_headings("energy measurement", source, rule="contains"), ["1.4"])
        self.assertEqual(volume._matching_headings("energy storage", source, rule="contains"), [])

    def test_exact_and_contained_title_words_are_distinct_queries(self):
        heading = 'Which section in the 2025 GovInfo CFR Title 17 Volume 1 is titled "Requirements"?'
        contains = 'Which section in the 2025 GovInfo CFR Title 17 Volume 1 has a title that contains "Requirements"?'
        chinese = '在2025年版GovInfo CFR第17篇第1卷中，哪一条的标题含有“Requirements”？'
        self.assertEqual(volume.requested_heading(heading, with_rule=True), ("requirements", "exact"))
        for question in (contains, chinese):
            self.assertEqual(volume.requested_heading(question, with_rule=True), ("requirements", "contains"))
        source = {"1.2": b"# x y Requirements.", "1.3": b"# x y Reporting requirements.", "1.4": b"# x y Financial requirements."}
        self.assertEqual(volume._matching_headings("requirements", source, rule="exact"), ["1.2"])
        self.assertEqual(volume._matching_headings("requirements", source, rule="contains"), ["1.2", "1.3", "1.4"])
        self.assertEqual(volume._matching_headings("reporting", source, rule="exact"), [])
        self.assertEqual(volume._matching_headings("reporting", source, rule="contains"), ["1.3"])

    def test_quoted_heading_keeps_numbers_brackets_and_internal_coordinates(self):
        title = "Core Principle 4—Trading under § 3.55 for section 8a(2)(E)."
        question = f'Which section in the 2025 GovInfo CFR Title 17 Volume 1 is titled “{title}”?'
        phrase, rule = volume.requested_heading(question, with_rule=True)
        self.assertEqual(rule, "exact")
        self.assertIsNone(volume.requested_section(question))
        self.assertIn("4—trading under § 3.55 for section 8a(2)(e)", phrase)
        entries = {"3.4": f"# § 3.4 {title}\n".encode(), "3.5": f"# § 3.5 {title.replace('(E)', '(F)')}\n".encode()}
        self.assertEqual(volume._matching_headings(phrase, entries, rule=rule, normalization="literal"), ["3.4"])
        for invalid in (question.replace('2025', '2024'), question[:-1] + ' and who is exempt?',
                        question[:-1] + ' for section 3.4?', question[:-1] + ' or “Requirements”?',
                        question.replace('“', '').replace('”', '')):
            with self.subTest(invalid=invalid):
                self.assertIsNone(volume.requested_heading(invalid))
                self.assertIsNone(volume.requested_section(invalid))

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
