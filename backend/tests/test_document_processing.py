"""Document extraction and page provenance tests; no DB/model/API needed."""
from io import BytesIO
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from document_service import (
    DocumentValidationError, DocumentToolUnavailable, ExtractedDocument, TextSection,
    extract_document, extract_document_text, make_chunks, validate_filename,
)
from schemas import AskResponse, DocumentOut, SourceOut


class DocumentProcessingTests(unittest.TestCase):
    def test_filename_safety(self):
        self.assertEqual(validate_filename("my file.PDF"), "my file.PDF")
        for name in ("../a.pdf", r"a\b.pdf", "bad\x00.pdf", "bad.exe", ""):
            with self.subTest(name=name):
                with self.assertRaises(DocumentValidationError):
                    validate_filename(name)

    def test_text_without_fabricated_page(self):
        result = extract_document("policy.txt", b"hello\x00 world\r\nMonday")
        self.assertIsNone(result.page_count)
        self.assertEqual(result.sections[0].text, "hello world\nMonday")
        self.assertIsNone(result.sections[0].page_number)
        self.assertEqual(result.sections[0].extraction_method, "text")

    def test_invalid_text_and_empty_rejected(self):
        for raw in (b"", b" \n\t", b"\xff\xfe"):
            with self.assertRaises(DocumentValidationError):
                extract_document("bad.txt", raw)

    def test_markdown_and_compatibility_wrapper(self):
        self.assertEqual(extract_document_text("notes.md", b"# Heading\nDetails"), "# Heading\nDetails")

    def test_docx_paragraphs_and_tables(self):
        from docx import Document
        doc = Document()
        doc.add_paragraph("Customer policy")
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Reference"
        table.cell(0, 1).text = "GREEN 123"
        data = BytesIO()
        doc.save(data)
        result = extract_document("notes.docx", data.getvalue())
        self.assertIn("Reference | GREEN 123", result.sections[0].text)
        self.assertIsNone(result.sections[0].page_number)

    def test_invalid_docx(self):
        with self.assertRaises(DocumentValidationError):
            extract_document("a.docx", b"not a zip")

    def test_invalid_pdf_rejected(self):
        with self.assertRaises(DocumentValidationError):
            extract_document("invalid.pdf", b"not a PDF")

    def test_missing_binary_reports_unavailable(self):
        with patch("document_service.shutil.which", return_value=None):
            with self.assertRaises(DocumentToolUnavailable):
                extract_document("a.pdf", b"%PDF-1.7\n")

    def test_chunk_overlap_never_crosses_page(self):
        result = ExtractedDocument([
            TextSection("FIRST " * 400, 1, "pdf_text"),
            TextSection("SECOND " * 400, 3, "ocr"),
        ], 3, 1, 1)
        chunks = make_chunks(result)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all("SECOND" not in c.text for c in chunks if c.page_number == 1))
        self.assertTrue(all("FIRST" not in c.text for c in chunks if c.page_number == 3))
        self.assertEqual({c.page_number for c in chunks}, {1, 3})
        self.assertTrue(all(c.extraction_method == "ocr" for c in chunks if c.page_number == 3))

    def test_legacy_response_defaults_and_new_round_trip(self):
        response = AskResponse.model_validate({
            "answer": "old", "used_llm": False,
            "sources": [{"document": "old.pdf", "chunk_index": 0, "excerpt": "old", "similarity": 0.5}],
        })
        self.assertIsNone(response.sources[0].page_number)
        self.assertIsNone(response.sources[0].extraction_method)
        fresh = SourceOut(document="new.pdf", chunk_index=2, excerpt="A", similarity=.8,
                          page_number=3, extraction_method="ocr")
        self.assertEqual(SourceOut.model_validate(fresh.model_dump()).page_number, 3)
        self.assertIsNone(DocumentOut(id=1, filename="old.pdf", chunk_count=2).page_count)

    def test_real_mixed_pdf(self):
        for binary in ("pdfinfo", "pdftotext", "pdftoppm", "tesseract"):
            self.assertIsNotNone(shutil.which(binary), f"{binary} unavailable; rebuild backend")
        pdf = Path(__file__).parent / "fixtures" / "knowvia_page_demo.pdf"
        result = extract_document(pdf.name, pdf.read_bytes())
        self.assertEqual(result.page_count, 3)
        self.assertEqual(result.ocr_page_count, 1)
        self.assertEqual(result.unindexed_page_count, 1)
        self.assertEqual([(s.page_number, s.extraction_method) for s in result.sections],
                         [(1, "pdf_text"), (2, "ocr")])
        self.assertIn("BLUE-714", result.sections[0].text)
        self.assertIn("ORANGE 928", result.sections[1].text)
        self.assertTrue(all(c.page_number in (1, 2) for c in make_chunks(result)))


if __name__ == "__main__":
    unittest.main()
