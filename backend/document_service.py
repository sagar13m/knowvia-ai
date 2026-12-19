
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZipFile

from docx import Document
from pypdf import PdfReader


MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_DOCUMENT_CHARS = 1_000_000
MAX_PDF_PAGES = 200
MAX_DOCX_EXPANDED_SIZE = 40 * 1024 * 1024

SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".txt",
    ".md",
}


class DocumentValidationError(ValueError):
    """Raised when a document cannot be safely processed."""


def validate_filename(filename: str) -> str:
    filename = PurePosixPath(
        filename.replace("\\", "/")
    ).name.strip()

    if not filename:
        raise DocumentValidationError(
            "A valid filename is required."
        )

    if len(filename) > 255:
        raise DocumentValidationError(
            "Filename is too long."
        )

    if any(ord(char) < 32 for char in filename):
        raise DocumentValidationError(
            "Filename contains invalid characters."
        )

    extension = PurePosixPath(filename).suffix.lower()

    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentValidationError(
            "Unsupported file type. "
            "Upload PDF, DOCX, TXT or Markdown."
        )

    return filename


def extract_pdf_text(content: bytes) -> str:
    reader = PdfReader(BytesIO(content))

    if reader.is_encrypted:
        raise DocumentValidationError(
            "Password-protected PDFs are not supported."
        )

    if len(reader.pages) > MAX_PDF_PAGES:
        raise DocumentValidationError(
            f"PDF must contain no more than "
            f"{MAX_PDF_PAGES} pages."
        )

    pages = []
    total_chars = 0

    for page in reader.pages:
        page_text = page.extract_text() or ""
        total_chars += len(page_text) + 2

        if total_chars > MAX_DOCUMENT_CHARS:
            raise DocumentValidationError(
                "Extracted document text is too large."
            )

        pages.append(page_text)

    return "\n\n".join(pages)


def extract_docx_text(content: bytes) -> str:
    with ZipFile(BytesIO(content)) as archive:
        expanded_size = sum(
            item.file_size
            for item in archive.infolist()
        )

        if expanded_size > MAX_DOCX_EXPANDED_SIZE:
            raise DocumentValidationError(
                "The expanded DOCX file is too large."
            )

        if "word/document.xml" not in archive.namelist():
            raise DocumentValidationError(
                "Invalid DOCX document."
            )

    document = Document(BytesIO(content))

    paragraphs = [
        paragraph.text
        for paragraph in document.paragraphs
        if paragraph.text.strip()
    ]

    for table in document.tables:
        for row in table.rows:
            cells = [
                cell.text.strip()
                for cell in row.cells
            ]

            paragraphs.append(" | ".join(cells))

    return "\n\n".join(paragraphs)


def extract_plain_text(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")

    except UnicodeDecodeError as exc:
        raise DocumentValidationError(
            "Text files must use UTF-8 encoding."
        ) from exc


def extract_document_text(
    filename: str,
    content: bytes,
) -> str:
    filename = validate_filename(filename)

    if not content:
        raise DocumentValidationError(
            "The uploaded document is empty."
        )

    if len(content) > MAX_FILE_SIZE:
        raise DocumentValidationError(
            "Maximum supported file size is 10 MB."
        )

    extension = PurePosixPath(filename).suffix.lower()

    try:
        if extension == ".pdf":
            text = extract_pdf_text(content)

        elif extension == ".docx":
            text = extract_docx_text(content)

        else:
            text = extract_plain_text(content)

    except DocumentValidationError:
        raise

    except Exception as exc:
        raise DocumentValidationError(
            "Unable to read this document. "
            "The file may be damaged or unsupported."
        ) from exc

    text = text.replace("\x00", "").strip()

    if not text:
        raise DocumentValidationError(
            "No readable text was found. "
            "Scanned documents may require OCR."
        )

    if len(text) > MAX_DOCUMENT_CHARS:
        raise DocumentValidationError(
            "Extracted document text exceeds "
            "the supported character limit."
        )

    return text
