"""Bounded document ingestion with real PDF page attribution and local OCR.

Poppler and Tesseract are installed in the backend image; no cloud OCR is used.
Only normalized text/chunks are persisted by the caller, not the PDF or images.
"""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import os
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal
from zipfile import ZipFile

from rag_core import chunk_text

MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_PDF_PAGES = 100
MAX_OCR_PAGES = 20
MAX_TEXT_CHARS = 500_000
MAX_TEXT_BYTES = 2_000_000
MAX_DOCX_EXPANDED_BYTES = 50 * 1024 * 1024
PDF_DEADLINE_SECONDS = 180
OCR_NATIVE_THRESHOLD = 24  # sparse text pages may be scanned or mixed
_ALLOWED = {".pdf", ".docx", ".txt", ".md"}
_PDF_SLOTS = BoundedSemaphore(2)
ExtractionMethod = Literal["pdf_text", "ocr", "text"]


class DocumentValidationError(ValueError):
    pass


class DocumentToolUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class TextSection:
    text: str
    page_number: int | None
    extraction_method: ExtractionMethod


@dataclass(frozen=True)
class ExtractedDocument:
    sections: list[TextSection]
    page_count: int | None = None
    ocr_page_count: int | None = None
    unindexed_page_count: int | None = None


@dataclass(frozen=True)
class IndexedChunk:
    text: str
    page_number: int | None
    extraction_method: ExtractionMethod


def validate_filename(filename: str) -> str:
    name = filename.strip()
    if not name or len(name) > 255 or any(c in name for c in ("/", "\\")) or any(ord(c) < 32 for c in name):
        raise DocumentValidationError("Invalid document filename.")
    if Path(name).suffix.lower() not in _ALLOWED:
        raise DocumentValidationError("Choose a PDF, DOCX, TXT or Markdown file.")
    return name


def normalize(text: str) -> str:
    # PostgreSQL text cannot store NUL bytes; remove control characters while
    # preserving line breaks and tabs for source readability.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or (ord(c) >= 32 and ord(c) != 127)).strip()


def _alnum(text: str) -> int:
    return sum(c.isalnum() for c in text)


def _read_text(path: Path) -> str:
    with path.open("rb") as handle:
        content = handle.read(MAX_TEXT_BYTES + 1)
    if len(content) > MAX_TEXT_BYTES:
        raise DocumentValidationError("Extracted text exceeds the document processing limit.")
    return normalize(content.decode("utf-8", errors="replace"))


def _run(args: list[str], deadline: float, stage: str, stdout_path: Path | None = None, timeout: int = 20) -> None:
    left = deadline - monotonic()
    if left <= 0:
        raise DocumentValidationError("PDF processing timed out. Split the PDF into smaller files.")
    # No shell, no user-provided flags or file paths. Linux process limits
    # cap native tool address space and generated files when prlimit exists.
    command = args
    if shutil.which("prlimit"):
        command = ["prlimit", "--as=1073741824", "--fsize=16777216", "--", *args]
    env = {**os.environ, "LC_ALL": "C", "OMP_THREAD_LIMIT": "1"}
    # Do not pass application secrets through to the native PDF/OCR tools.
    env = {key: value for key, value in env.items()
           if key in {"PATH", "HOME", "LC_ALL", "OMP_THREAD_LIMIT", "LANG", "TESSDATA_PREFIX", "LD_LIBRARY_PATH", "TMPDIR"}}
    try:
        if stdout_path is None:
            subprocess.run(command, check=True, timeout=min(left, timeout),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        else:
            with stdout_path.open("wb") as output:
                subprocess.run(command, check=True, timeout=min(left, timeout),
                               stdout=output, stderr=subprocess.DEVNULL, env=env)
    except FileNotFoundError:
        raise DocumentToolUnavailable("PDF/OCR tools are unavailable. Rebuild the backend image.") from None
    except subprocess.TimeoutExpired:
        raise DocumentValidationError(f"{stage} timed out. Split the PDF or use a smaller scan.") from None
    except subprocess.CalledProcessError:
        raise DocumentValidationError(f"{stage} failed. The PDF may be encrypted, damaged, or too complex.") from None


def _extract_pdf(raw: bytes) -> ExtractedDocument:
    if b"%PDF-" not in raw[:1024]:
        raise DocumentValidationError("This file is not a valid PDF.")
    for executable in ("pdfinfo", "pdftotext", "pdftoppm", "tesseract"):
        if not shutil.which(executable):
            raise DocumentToolUnavailable("PDF/OCR tools are unavailable. Rebuild the backend image.")
    if not _PDF_SLOTS.acquire(blocking=False):
        raise DocumentToolUnavailable("PDF processing is busy. Please retry in a moment.")
    try:
        with TemporaryDirectory(prefix="knowvia-pdf-") as temporary:
            work = Path(temporary)
            pdf = work / "input.pdf"
            pdf.write_bytes(raw)
            deadline = monotonic() + PDF_DEADLINE_SECONDS
            info_path = work / "info.txt"
            _run(["pdfinfo", str(pdf)], deadline, "PDF inspection", stdout_path=info_path)
            info = _read_text(info_path)
            if re.search(r"^Encrypted:\s+yes\b", info, re.M | re.I):
                raise DocumentValidationError("Password-protected or encrypted PDFs are not supported.")
            matches = re.findall(r"^Pages:[ \t]+(\d+)[ \t]*$", info, re.M)
            if not matches:
                raise DocumentValidationError("Unable to determine the PDF page count.")
            count = int(matches[-1])
            if not 1 <= count <= MAX_PDF_PAGES:
                raise DocumentValidationError(f"PDFs must contain 1–{MAX_PDF_PAGES} pages.")
            sections = []
            total_chars = 0
            attempts = ocr_pages = unindexed = 0
            for page in range(1, count + 1):
                number = str(page)
                native_path = work / "native.txt"
                native_path.unlink(missing_ok=True)
                _run(["pdftotext", "-f", number, "-l", number, "-enc", "UTF-8",
                      "-nopgbrk", str(pdf), str(native_path)], deadline, f"Text extraction on page {page}")
                text = _read_text(native_path)
                method: ExtractionMethod = "pdf_text"

                if _alnum(text) < OCR_NATIVE_THRESHOLD:
                    attempts += 1
                    if attempts > MAX_OCR_PAGES:
                        raise DocumentValidationError(
                            f"PDF needs OCR on more than {MAX_OCR_PAGES} pages. Split it into smaller PDFs."
                        )
                    image_prefix = work / "page"
                    image = work / "page.png"
                    ocr_path = work / "ocr.txt"
                    image.unlink(missing_ok=True)
                    ocr_path.unlink(missing_ok=True)
                    _run(["pdftoppm", "-f", number, "-l", number, "-r", "200",
                          "-scale-to", "2400", "-singlefile", "-gray", "-png",
                          str(pdf), str(image_prefix)], deadline, f"Rendering page {page}")
                    _run(["tesseract", str(image), "stdout", "-l", "eng", "--psm", "3"],
                         deadline, f"OCR on page {page}", stdout_path=ocr_path, timeout=30)
                    recognized = _read_text(ocr_path)
                    # Prefer native content unless OCR yields more usable text.
                    # Never concatenate OCR/native duplicates of one page.
                    if _alnum(recognized) > _alnum(text):
                        text, method = recognized, "ocr"
                    image.unlink(missing_ok=True)
                    ocr_path.unlink(missing_ok=True)

                if not _alnum(text):
                    unindexed += 1
                    continue
                total_chars += len(text)
                if total_chars > MAX_TEXT_CHARS:
                    raise DocumentValidationError("Extracted text exceeds 500,000 characters. Split the PDF.")
                sections.append(TextSection(text, page, method))
                if method == "ocr":
                    ocr_pages += 1
            if not sections:
                raise DocumentValidationError("No readable text found in the PDF. Try a clearer English scan.")
            return ExtractedDocument(sections, count, ocr_pages, unindexed)
    except OSError:
        raise DocumentValidationError("Unable to read or render the PDF.") from None
    finally:
        _PDF_SLOTS.release()


def _extract_docx(raw: bytes) -> str:
    from docx import Document
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 2000 or sum(item.file_size for item in entries) > MAX_DOCX_EXPANDED_BYTES:
                raise DocumentValidationError("DOCX expanded-size limit exceeded.")
            if any(item.flag_bits & 1 for item in entries):
                raise DocumentValidationError("Encrypted DOCX files are not supported.")
            if "word/document.xml" not in archive.namelist():
                raise DocumentValidationError("Invalid DOCX file.")
        doc = Document(BytesIO(raw))
        # Word page numbers depend on layout and are not fabricated.
        # Read paragraphs and tables in body order.
        from docx.table import Table
        parts = []
        for item in doc.iter_inner_content():
            if isinstance(item, Table):
                parts.extend(" | ".join(cell.text for cell in row.cells) for row in item.rows)
            else:
                parts.append(item.text)
        return normalize("\n".join(parts))
    except DocumentValidationError:
        raise
    except Exception:
        raise DocumentValidationError("Unable to read this DOCX file.") from None


def extract_document(filename: str, raw: bytes) -> ExtractedDocument:
    name = validate_filename(filename)
    if not raw or len(raw) > MAX_FILE_SIZE:
        raise DocumentValidationError("Choose a non-empty file no larger than 10 MB.")
    extension = Path(name).suffix.lower()
    if extension == ".pdf":
        return _extract_pdf(raw)
    if extension == ".docx":
        text = _extract_docx(raw)
    else:
        try:
            text = normalize(raw.decode("utf-8-sig"))
        except UnicodeDecodeError:
            raise DocumentValidationError("Text and Markdown files must use UTF-8 encoding.") from None
    if not _alnum(text):
        raise DocumentValidationError("No readable text found in the document.")
    if len(text) > MAX_TEXT_CHARS:
        raise DocumentValidationError("Extracted text exceeds 500,000 characters. Split the document.")
    return ExtractedDocument([TextSection(text, None, "text")])


def extract_document_text(filename: str, raw: bytes) -> str:
    """Compatibility wrapper for any earlier helper consumers."""
    return "\n\n".join(section.text for section in extract_document(filename, raw).sections)


def make_chunks(document: ExtractedDocument) -> list[IndexedChunk]:
    # Crucial invariant: overlap never crosses a PDF page boundary.
    return [
        IndexedChunk(text, section.page_number, section.extraction_method)
        for section in document.sections
        for text in chunk_text(section.text)
    ]
