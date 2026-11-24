"""Local private PDF text layers preserve original physical page coordinates."""

from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import unittest
from unittest.mock import patch

from autoresearch import private_pdf, private_pdf_capture, project_private_oks, tabular_source
from autoresearch.contracts import ResearchError


def scientific_pdf(first="Reference run; black background and reference tile.",
                   second="Calibration record: diffuse reflectance, 0.47.",
                   third="Separate specimen and uncalibrated surface."):
    from reportlab.pdfgen.canvas import Canvas
    stream = BytesIO()
    document = Canvas(stream, invariant=True)
    for value in (first, second, third):
        if value:
            document.drawString(52, 730, value)
        else:
            document.rect(52, 690, 140, 30)
        document.showPage()
    document.save()
    return stream.getvalue()


@unittest.skipUnless(private_pdf.available(), "Private PDF proof uses the pinned local reports extra on POSIX.")
class PrivatePdfTests(unittest.TestCase):
    def test_explicit_selection_matches_native_original_page_and_offsets(self):
        raw = scientific_pdf()
        self.assertEqual(private_pdf.read_bytes(b64encode(raw).decode()), raw)
        page, = private_pdf.extract(raw, page=2)
        self.assertEqual((page.number, page.total), (2, 3))
        self.assertIn("diffuse reflectance", page.text)
        self.assertNotIn("uncalibrated", page.text)
        start = page.text.index("diffuse reflectance")
        locator = {"kind": "pdf_page", "value": f"2:{start}-{start + len('diffuse reflectance')}"}
        captured = private_pdf.bind(page, locator)
        actual = tabular_source.extract_selection(raw, locator)
        self.assertEqual(captured.excerpt, actual["text"].encode())
        self.assertEqual(captured.provenance["page_text_sha256"], actual["page_text_sha256"])
        self.assertEqual(captured.provenance["selection_sha256"], actual["text_sha256"])
        self.assertEqual(captured.provenance["page"], 2)
        self.assertEqual(captured.provenance["document_pages"], 3)
        self.assertEqual(sha256(page.text.encode()).hexdigest(), captured.provenance["page_text_sha256"])

    def test_full_candidate_readback_retains_physical_pages_and_rejects_image_only_page(self):
        raw = scientific_pdf(second="")
        pages = private_pdf.extract(raw)
        self.assertEqual([p.number for p in pages], [1, 2, 3])
        self.assertEqual([p.total for p in pages], [3, 3, 3])
        self.assertTrue(pages[0].text.strip())
        self.assertEqual(pages[1].text, "")
        with self.assertRaises(ResearchError) as empty:
            private_pdf.bind(pages[1], {"kind": "pdf_page", "value": "2"})
        self.assertEqual(empty.exception.code, "EMPTY_PDF_PAGE")
        with self.assertRaises(ResearchError) as outside:
            private_pdf.extract(raw, page=4)
        self.assertEqual(outside.exception.code, "INVALID_LOCATOR")

    def test_workbench_pdf_attachment_binds_the_same_physical_page_as_its_search_candidate(self):
        raw = scientific_pdf()
        wire = {"file_name": "reflectance.pdf", "bytes_base64": b64encode(raw).decode()}
        attachment = project_private_oks.parse_attachment(wire)
        self.assertEqual(attachment.wire(), wire)
        self.assertNotIn("pdf_page", attachment.summary())
        locator = {"kind": "pdf_page", "value": "2"}
        selected = private_pdf_capture.select_explicit(project_private_oks.parse_attachment({**wire, "locator": locator}))
        candidate, binding = private_pdf_capture._candidate_pages(raw)["raw/page-2.md"]
        self.assertEqual((selected.excerpt, selected.page_provenance), (candidate, binding["pdf_page"]))
        source, selection = selected.evidence()
        self.assertEqual((source["bytes_base64"], source["media_type"], selection["locator"]),
                         (wire["bytes_base64"], "application/pdf", locator))
        with self.assertRaises(ResearchError):
            project_private_oks.parse_attachment({**wire, "locator": {"kind": "text_lines", "value": "2"}})

    def test_encrypted_original_and_private_only_bytes_are_bounded(self):
        from pypdf import PdfReader, PdfWriter
        source = PdfReader(BytesIO(scientific_pdf()), strict=True)
        writer = PdfWriter()
        for page in source.pages:
            writer.add_page(page)
        writer.encrypt("local-fixture-only")
        encrypted = BytesIO()
        writer.write(encrypted)
        with self.assertRaises(ResearchError) as error:
            private_pdf.extract(encrypted.getvalue(), page=1)
        self.assertEqual(error.exception.code, "PRIVATE_PDF_ENCRYPTED")
        with self.assertRaises(ResearchError) as too_large:
            private_pdf.read_bytes(b64encode(b"%PDF-" + b"x" * private_pdf.MAX_BYTES).decode())
        self.assertIn(too_large.exception.code, {"SOURCE_TOO_LARGE", "INVALID_PROJECT_PRIVATE_PDF"})

    def test_invalid_locators_and_missing_pinned_parser_fail_closed(self):
        for value in ("0", "01", "1-2", "2:1-1", "2:3-1", "17", "2:00-1", "2;anything"):
            with self.subTest(value=value), self.assertRaises(ResearchError) as error:
                private_pdf.parse_locator({"kind": "pdf_page", "value": value})
            self.assertEqual(error.exception.code, "INVALID_LOCATOR")
        with patch.object(private_pdf, "available", return_value=False), self.assertRaises(ResearchError) as missing:
            private_pdf.extract(scientific_pdf(), page=2)
        self.assertEqual(missing.exception.code, "PRIVATE_PDF_PARSER_UNAVAILABLE")
