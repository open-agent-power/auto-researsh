import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import search_govinfo as search


class GovInfoSearchTest(unittest.TestCase):
    def sections(self, lead):
        xml = f"""<ROOT><PART><HD>PART 32—Payroll</HD><SUBPART><HD>Notice</HD>
        <SECTION><SECTNO>§ 32.4</SECTNO><SUBJECT>Response</SUBJECT><P>{lead}</P></SECTION>
        <SECTION><SECTNO>§ 32.3</SECTNO><SUBJECT>Notice</SUBJECT><P>Notice period.</P></SECTION>
        <SECTION><SECTNO>§§ 32.5-32.8</SECTNO><RESERVED>[Reserved]</RESERVED></SECTION>
        </SUBPART></PART></ROOT>"""
        return search.volume_sections(xml.encode())

    def test_single_citation_opens_actual_record_with_scope(self):
        sections = self.sections("Respond after notice under § 32.3, as specified.")
        result = search.follow_first_citation("§ 32.4", sections)
        self.assertEqual(result["target"], "§ 32.3")
        self.assertEqual(result["record"]["paragraphs"], [{"p": 1, "text": "Notice period."}])
        self.assertEqual(result["record"]["scope"], ["PART 32—Payroll", "Notice"])
        self.assertEqual(search.read_section("§§ 32.5-32.8", sections)["title"], "[Reserved]")

    def test_ambiguous_external_and_absent_sources_wait(self):
        for text in ("See §§ 32.3-32.5.", "See § 32.3, and 32.5.",
                     "See § 32.3 of title 12.", "See 12 C.F.R. and the rule under § 32.3.",
                     "See § 32.3 or § 32.4.", "See § 33.3.", "See § 32.4.", "See § 32.9."):
            with self.subTest(text=text):
                result = search.follow_first_citation("§ 32.4", self.sections(text))
                self.assertEqual(result["status"], "waiting")
                self.assertNotIn("record", result)
