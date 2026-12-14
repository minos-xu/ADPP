from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError
from pypdf import PdfReader, PdfWriter

from app.models import DocumentText
from app.note_schemas import AnchorDraft, NoteUpdate
from app.services.anchors import resolve_anchor, resolve_document_location
from app.services.documents import CONTENT_TYPES, DocumentError
from app.services.rag.indexing import snapshot_chunks
from app.services.reading_text import TextSnapshot, _assemble, extract_reading_text
from tests.utils.documents import make_docx, make_pdf


def snapshot(text: str, kind: str, **position: int) -> DocumentText:
    return DocumentText(
        document_id=uuid4(),
        text_revision="a" * 64,
        canonical_text=text,
        text_status="ready",
        segments_json=[
            {"id": "target", "kind": kind, "start": 0, "end": len(text), **position}
        ],
    )


def draft(quote: str, **fields: object) -> AnchorDraft:
    return AnchorDraft.model_validate(
        {"text_revision": "a" * 64, "segment_id": "target", "quote": quote, **fields}
    )


def stored_snapshot(value: TextSnapshot) -> DocumentText:
    return DocumentText(
        document_id=uuid4(),
        text_revision=value.revision,
        canonical_text=value.text,
        text_status=value.status,
        segments_json=value.segments,
        page_count=value.page_count,
    )


def test_exact_unicode_anchor_and_server_context() -> None:
    original = snapshot("甲🧪é尾", "paragraph", paragraph=4)
    anchor = resolve_anchor(
        original, draft("🧪é", start=1, end=3, prefix="untrusted"), for_write=True
    )
    assert anchor.position and anchor.position.paragraph == 4
    assert anchor.prefix == "甲"
    assert anchor.suffix == "尾"
    with pytest.raises(DocumentError) as error:
        resolve_anchor(original, draft("🧪é", start=1, end=4), for_write=True)
    assert error.value.status_code == 422


def test_table_columns_and_markdown_source_lines() -> None:
    table = snapshot("甲\t乙🧪\t丙", "table_row", table=3, row=7)
    position = resolve_anchor(table, draft("乙🧪", start=2, end=4)).position
    assert position
    assert (position.table, position.row, position.column, position.end_column) == (
        3,
        7,
        2,
        2,
    )
    markdown = snapshot(
        "# 标题\n正文\n结束", "markdown", source_line=5, source_end_line=7
    )
    position = resolve_anchor(markdown, draft("正文\n结束", start=5, end=10)).position
    assert position
    assert (position.source_line, position.source_end_line) == (6, 7)


def test_pdf_ambiguity_and_safe_page_fallback() -> None:
    original = snapshot("repeated repeated\nreal\tpage", "page", page=9)
    ambiguous = resolve_anchor(original, draft("repeated"))
    assert ambiguous.resolution == "ambiguous"
    assert ambiguous.start is None
    assert ambiguous.position and ambiguous.position.page == 9
    coarse = resolve_anchor(original, draft("missing"))
    assert coarse.resolution == "segment_only"
    assert coarse.position and coarse.position.page == 9
    exact = resolve_anchor(original, draft("real page"))
    assert exact.resolution == "exact"
    assert exact.quote == "real\tpage"
    assert exact.start == 18 and exact.end == 27


def test_old_anchor_requires_confirmation_and_a_unique_match() -> None:
    original = snapshot("甲同句乙\n甲同句丙", "paragraph", paragraph=1)
    old = draft(
        "同句", text_revision="b" * 64, start=0, end=2, prefix="甲", suffix="丙"
    )
    with pytest.raises(DocumentError) as error:
        resolve_anchor(original, old, for_write=True)
    assert error.value.status_code == 409
    replacement = resolve_anchor(original, old)
    assert replacement.resolution == "exact"
    assert replacement.text_revision == original.text_revision
    assert (replacement.start, replacement.end) == (6, 8)
    assert old.text_revision == "b" * 64
    ambiguous = resolve_anchor(original, draft("同句", text_revision="b" * 64))
    assert ambiguous.resolution == "ambiguous"
    assert ambiguous.position is None
    stale = resolve_anchor(original, draft("已删除", text_revision="b" * 64))
    assert stale.resolution == "stale"
    assert stale.position is None


def test_reject_missing_snapshot_offsets_and_client_position() -> None:
    with pytest.raises(DocumentError) as error:
        resolve_anchor(None, draft("甲"))
    assert error.value.status_code == 409
    with pytest.raises(DocumentError) as error:
        resolve_anchor(snapshot("甲", "page", page=1), draft("甲"), for_write=True)
    assert error.value.status_code == 422
    with pytest.raises(ValidationError):
        draft("甲", start=0)
    with pytest.raises(ValidationError):
        draft("甲", start=0, end=1, position={"page": 99})
    with pytest.raises(ValidationError):
        NoteUpdate.model_validate({"expected_updated_at": "2026-12-13T00:00:00Z"})


def test_indexed_spans_are_canonical_and_do_not_cross_segments() -> None:
    original = _assemble(
        CONTENT_TYPES[".pdf"],
        [
            ("", {"id": "page-1", "kind": "page", "page": 1}),
            ("  甲🧪乙", {"id": "page-2", "kind": "page", "page": 2}),
            ("  自然段。", {"id": "page-3", "kind": "page", "page": 3}),
        ],
        page_count=3,
    )
    chunks = list(snapshot_chunks(original, 500, 12, 2))
    assert [entry.segment_id for entry in chunks] == ["page-2", "page-3"]
    for entry in chunks:
        chunk = entry.chunk
        segment = next(
            meta for meta in original.segments if meta["id"] == entry.segment_id
        )
        assert int(segment["start"]) <= chunk.start < chunk.end <= int(segment["end"])
        assert original.text[chunk.start : chunk.end] == chunk.content


def test_markdown_bom_crlf_and_fenced_pseudo_heading(tmp_path: Path) -> None:
    source = tmp_path / "heading.md"
    source.write_bytes(
        "\ufeff# 重复\r\n\r\n```md\r\n# 围栏内\r\n```\r\n\r\n# 重复\r\n".encode()
    )
    result = extract_reading_text(source, CONTENT_TYPES[".md"])
    assert [meta["id"] for meta in result.segments] == ["line-1", "line-3", "line-7"]
    assert [meta.get("level") for meta in result.segments] == [1, None, 1]
    assert "\r" not in result.text and "\ufeff" not in result.text


def test_real_pdf_anchor_counts_a_blank_first_page(tmp_path: Path) -> None:
    path = tmp_path / "page.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=100)
    writer.add_page(PdfReader(BytesIO(make_pdf("Verified second page"))).pages[0])
    writer.write(path)
    original = stored_snapshot(extract_reading_text(path, CONTENT_TYPES[".pdf"]))
    anchor = resolve_anchor(
        original,
        draft(
            "Verified second page",
            text_revision=original.text_revision,
            segment_id="page-2",
        ),
    )
    assert anchor.resolution == "exact"
    assert anchor.position and anchor.position.page == 2
    assert original.page_count == 2


def test_real_docx_table_cell_has_a_structural_position(tmp_path: Path) -> None:
    path = tmp_path / "table.docx"
    path.write_bytes(make_docx("Start here"))
    original = stored_snapshot(extract_reading_text(path, CONTENT_TYPES[".docx"]))
    anchor = resolve_anchor(
        original,
        draft(
            "Council budget",
            text_revision=original.text_revision,
            segment_id="table-1-row-1",
            start=0,
            end=14,
        ),
    )
    assert anchor.position
    assert (anchor.position.table, anchor.position.row, anchor.position.column) == (
        1,
        1,
        1,
    )
    assert anchor.position.page is None


def test_pdf_page_only_can_be_saved_without_inventing_an_offset() -> None:
    pdf = snapshot("double double", "page", page=3)
    candidate = draft("double")
    assert resolve_anchor(pdf, candidate).resolution == "ambiguous"
    saved = resolve_anchor(pdf, draft("double", page_only=True), for_write=True)
    assert saved.resolution == "segment_only"
    assert saved.page_only
    assert saved.start is None and saved.end is None
    assert saved.position and saved.position.page == 3
    assert (
        resolve_anchor(pdf, draft("unique", page_only=True)).resolution
        == "segment_only"
    )
    unique = snapshot("unique excerpt", "page", page=2)
    assert (
        resolve_anchor(unique, draft("unique", page_only=True)).resolution
        == "segment_only"
    )


def test_page_only_cannot_be_supplied_for_a_docx_paragraph_or_with_offsets() -> None:
    with pytest.raises(ValidationError):
        draft("word", page_only=True, start=0, end=4)
    with pytest.raises(DocumentError):
        resolve_anchor(
            snapshot("word", "paragraph", paragraph=1),
            draft("word", page_only=True),
            for_write=True,
        )


def test_legacy_citation_resolves_only_unique_evidence_across_segments() -> None:
    original = snapshot("甲🧪证据\n证据重复", "markdown", source_line=2)
    original.segments_json = [
        {"id": "one", "kind": "markdown", "start": 0, "end": 4, "source_line": 2},
        {"id": "two", "kind": "markdown", "start": 5, "end": 9, "source_line": 3},
    ]
    anchor = resolve_document_location(original, original.document_id, "🧪证据")
    assert anchor and (anchor.segment_id, anchor.start, anchor.end) == ("one", 1, 4)
    assert resolve_document_location(original, original.document_id, "证据") is None
    assert resolve_document_location(original, original.document_id, "missing") is None
    assert resolve_document_location(original, uuid4(), "🧪证据") is None
