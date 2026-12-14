"""Bounded, deterministic text coordinates for the reading UI."""

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile

from docx import Document as OpenDocx
from docx.opc.exceptions import PackageNotFoundError
from docx.text.paragraph import Paragraph
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.services.documents import CONTENT_TYPES, DocumentError, validate_docx

MAX_TEXT = 500_000
MAX_SEGMENTS = 2_000
MAX_BLOCK = 8_000
MAX_PDF_PAGES = 500
PROFILE = "reading-v1"


@dataclass(frozen=True)
class TextSnapshot:
    revision: str
    text: str
    segments: list[dict[str, str | int]]
    status: str
    truncated: bool
    page_count: int | None


def _normalize(text: str) -> str:
    # PostgreSQL text cannot store NULs emitted by some document extractors.
    text = text.replace("\x00", "")
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))


def _docx_blocks(path: Path) -> Iterator[tuple[str, dict[str, str | int]]]:
    validate_docx(path)
    paragraph = table = 0
    for block in OpenDocx(str(path)).iter_inner_content():
        if isinstance(block, Paragraph):
            paragraph += 1
            heading = re.fullmatch(
                r"Heading ([1-9])", block.style.name if block.style else ""
            )
            meta: dict[str, str | int] = {
                "id": f"p-{paragraph}",
                "kind": "heading" if heading else "paragraph",
                "paragraph": paragraph,
            }
            if heading:
                meta["level"] = int(heading[1])
            yield block.text, meta
        else:
            table += 1
            for row, cells in enumerate(block.rows, 1):
                yield (
                    "\t".join(cell.text.replace("\t", " ") for cell in cells.cells),
                    {
                        "id": f"table-{table}-row-{row}",
                        "kind": "table_row",
                        "table": table,
                        "row": row,
                    },
                )


def _markdown_blocks(source: str) -> Iterator[tuple[str, dict[str, str | int]]]:
    """Keep fenced code, tables, and list paragraphs together when paging."""
    lines = source.splitlines(keepends=True)
    first = 0
    fence = ""
    for i, line in enumerate(lines):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            if fence:
                marker_text = marker[1]
                if (
                    marker_text[0] == fence[0]
                    and len(marker_text) >= len(fence)
                    and not line[marker.end() :].strip()
                ):
                    fence = ""
            else:
                fence = marker[1]
            continue
        if not fence and i > first and re.match(r"^ {0,3}#{1,6}\s", line):
            yield _markdown_block(lines, first, i)
            first = i
        if not fence and not line.strip():
            yield _markdown_block(lines, first, i + 1)
            first = i + 1
    if first < len(lines):
        yield _markdown_block(lines, first, len(lines))


def _markdown_block(
    lines: list[str], first: int, end: int
) -> tuple[str, dict[str, str | int]]:
    meta: dict[str, str | int] = {
        "id": f"line-{first + 1}",
        "kind": "markdown",
        "source_line": first + 1,
        "source_end_line": end,
    }
    heading = re.match(r"^ {0,3}(#{1,6})\s", lines[first])
    if heading:
        meta["level"] = len(heading[1])
    return "".join(lines[first:end]), meta


def _assemble(
    content_type: str,
    blocks: Iterable[tuple[str, dict[str, str | int]]],
    *,
    page_count: int | None = None,
    truncated: bool = False,
) -> TextSnapshot:
    pieces: list[str] = []
    segments: list[dict[str, str | int]] = []
    size = 0
    for raw_text, meta in blocks:
        if len(segments) >= MAX_SEGMENTS or size + 2 >= MAX_TEXT:
            truncated = True
            break
        text = _normalize(raw_text)
        if not text.strip() and meta["kind"] == "markdown":
            continue
        separator = "" if not pieces or meta["kind"] == "markdown" else "\n\n"
        start = size + len(separator)
        max_size = min(MAX_BLOCK, MAX_TEXT - start)
        if len(text) > max_size:
            text = text[:max_size]
            truncated = True
            if meta["kind"] == "markdown":
                meta["source_end_line"] = int(meta["source_line"]) + text.rstrip(
                    "\n"
                ).count("\n")
        size = start + len(text)
        pieces.append(separator + text)
        segments.append({**meta, "start": start, "end": size})
    canonical = "".join(pieces)
    status = "ready" if canonical.strip() else "empty"
    return _snapshot(content_type, canonical, segments, status, truncated, page_count)


def _snapshot(
    content_type: str,
    text: str,
    segments: list[dict[str, str | int]],
    status: str,
    truncated: bool,
    page_count: int | None,
) -> TextSnapshot:
    payload = [PROFILE, content_type, text, segments, status, truncated, page_count]
    revision = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False).encode()
    ).hexdigest()
    return TextSnapshot(revision, text, segments, status, truncated, page_count)


def extract_reading_text(path: Path, content_type: str) -> TextSnapshot:
    try:
        if content_type == CONTENT_TYPES[".pdf"]:
            with path.open("rb") as handle:
                reader = PdfReader(handle)
                if reader.is_encrypted:
                    raise DocumentError("Encrypted PDF is unsupported.")
                count = len(reader.pages)
                blocks: Iterator[tuple[str, dict[str, str | int]]] = (
                    (
                        reader.pages[index - 1].extract_text(),
                        {
                            "id": f"page-{index}",
                            "kind": "page",
                            "page": index,
                        },
                    )
                    for index in range(1, min(count, MAX_PDF_PAGES) + 1)
                )
                return _assemble(
                    content_type,
                    blocks,
                    page_count=count,
                    truncated=count > MAX_PDF_PAGES,
                )
        if content_type == CONTENT_TYPES[".docx"]:
            return _assemble(content_type, _docx_blocks(path))
        if content_type == CONTENT_TYPES[".md"]:
            with path.open(encoding="utf-8-sig") as handle:
                source = _normalize(handle.read(MAX_TEXT + 1))
            return _assemble(
                content_type,
                _markdown_blocks(source[:MAX_TEXT]),
                truncated=len(source) > MAX_TEXT,
            )
    except (
        DocumentError,
        OSError,
        PackageNotFoundError,
        BadZipFile,
        PyPdfError,
        SyntaxError,
        KeyError,
        ValueError,
    ):
        return _snapshot(content_type, "", [], "failed", False, None)
    return _snapshot(content_type, "", [], "failed", False, None)
