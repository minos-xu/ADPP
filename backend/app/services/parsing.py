"""Extract a bounded amount of text for the model."""

from collections.abc import Generator, Iterable
from pathlib import Path
from zipfile import BadZipFile

from docx import Document as OpenDocx
from docx.opc.exceptions import PackageNotFoundError
from docx.text.paragraph import Paragraph
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.services.documents import CONTENT_TYPES, DocumentError, validate_docx


def _pdf_text(path: Path) -> Generator[str, None, None]:
    with path.open("rb") as handle:
        reader = PdfReader(handle)
        if reader.is_encrypted:
            raise DocumentError("Encrypted PDF is unsupported.")
        for page in reader.pages:
            yield page.extract_text()


def _docx_text(path: Path) -> Generator[str, None, None]:
    validate_docx(path)
    document = OpenDocx(str(path))
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            yield block.text
        else:
            for row in block.rows:
                yield " | ".join(cell.text for cell in row.cells)


def _markdown_text(path: Path, limit: int) -> Generator[str, None, None]:
    with path.open(encoding="utf-8-sig") as handle:
        yield handle.read(limit + 1)


def _bounded_text(parts: Iterable[str], limit: int) -> tuple[str, bool]:
    fragments: list[str] = []
    total = 0
    for part in parts:
        if not part.strip():
            continue
        fragment = ("\n\n" if fragments else "") + part
        remaining = limit - total
        if len(fragment) > remaining:
            fragments.append(fragment[:remaining])
            return "".join(fragments).strip(), True
        fragments.append(fragment)
        total += len(fragment)
    return "".join(fragments).strip(), False


def parse_document(path: Path, content_type: str, limit: int) -> tuple[str, bool]:
    if content_type == CONTENT_TYPES[".pdf"]:
        parts = _pdf_text(path)
    elif content_type == CONTENT_TYPES[".docx"]:
        parts = _docx_text(path)
    elif content_type == CONTENT_TYPES[".md"]:
        parts = _markdown_text(path, limit)
    else:
        raise DocumentError("Unsupported stored document type.")
    try:
        text, truncated = _bounded_text(parts, limit)
    except (
        PyPdfError,
        BadZipFile,
        PackageNotFoundError,
        SyntaxError,
        KeyError,
        ValueError,
        OSError,
    ) as exc:
        if isinstance(exc, DocumentError):
            raise
        raise DocumentError(
            "Could not read the document. It is missing or corrupt."
        ) from exc
    finally:
        parts.close()

    if not text:
        if content_type == CONTENT_TYPES[".pdf"]:
            raise DocumentError(
                "No PDF text found. Scanned PDFs require OCR, which is unsupported."
            )
        raise DocumentError("The document has no extractable text.")
    return text, truncated
