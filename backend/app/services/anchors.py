"""Validate selections against the current canonical reading snapshot."""

import re
import unicodedata
from typing import Literal
from uuid import UUID

from app.models import DocumentText
from app.note_schemas import Anchor, AnchorDraft, AnchorPosition
from app.services.documents import DocumentError


def _position(
    segment: dict[str, str | int],
    text: str,
    start: int | None = None,
    end: int | None = None,
) -> AnchorPosition:
    position = AnchorPosition.model_validate(segment)
    if start is not None and end is not None:
        if position.kind == "table_row":
            position.column = text.count("\t", 0, start) + 1
            position.end_column = text.count("\t", 0, end - 1) + 1
        if position.source_line is not None:
            first_line = position.source_line
            position.source_line = first_line + text.count("\n", 0, start)
            position.source_end_line = first_line + text.count("\n", 0, end - 1)
    return position


def _matches(text: str, draft: AnchorDraft, *, pdf: bool) -> list[tuple[int, int]]:
    quote = draft.quote
    if pdf:
        parts = unicodedata.normalize("NFC", quote).split()
        pattern = r"\s+".join(re.escape(part) for part in parts)
        # Lookahead counts overlapping occurrences as ambiguous too.
        spans = (match.span(1) for match in re.finditer(f"(?=({pattern}))", text))
    else:
        spans = (
            (match.start(), match.start() + len(quote))
            for match in re.finditer(f"(?={re.escape(quote)})", text)
        )
    matches = []
    for start, end in spans:
        if end - start > 2000:
            continue
        if draft.prefix and not text.endswith(draft.prefix, 0, start):
            continue
        if draft.suffix and not text.startswith(draft.suffix, end):
            continue
        matches.append((start, end))
        if len(matches) == 2:
            break
    return matches


def resolve_anchor(
    snapshot: DocumentText | None, draft: AnchorDraft, *, for_write: bool = False
) -> Anchor:
    if snapshot is None or snapshot.text_status != "ready":
        raise DocumentError(
            "The reading snapshot is unavailable.", 409, code="snapshot_unavailable"
        )
    changed = draft.text_revision != snapshot.text_revision
    if for_write and changed:
        raise DocumentError(
            "Reading revision changed. Reload the document.", 409, code="anchor_stale"
        )

    base = {**draft.model_dump(), "document_id": snapshot.document_id}
    segment = next(
        (entry for entry in snapshot.segments_json if entry["id"] == draft.segment_id),
        None,
    )
    if segment is None:
        if changed:
            return Anchor(**base, resolution="stale")
        raise DocumentError(
            "The selected reading segment does not exist.", 422, code="invalid_anchor"
        )

    text = snapshot.canonical_text[int(segment["start"]) : int(segment["end"])]
    if draft.page_only:
        if changed:
            return Anchor(**base, resolution="stale")
        if segment["kind"] != "page":
            raise DocumentError(
                "Page-only locations require a PDF page.", 422, code="invalid_anchor"
            )
        return Anchor(
            **base, resolution="segment_only", position=_position(segment, text)
        )
    start, end = draft.start, draft.end
    if not changed and start is not None and end is not None:
        # A non-PDF selection can extend into following blocks. Both offsets
        # remain relative to the first block, including canonical separators.
        if end > len(text) and segment["kind"] != "page":
            origin = int(segment["start"])
            if start >= len(text) or not any(
                int(part["start"]) < origin + end <= int(part["end"])
                for part in snapshot.segments_json
            ):
                raise DocumentError(
                    "Invalid selection boundaries.", 422, code="invalid_anchor"
                )
            text = snapshot.canonical_text[origin : origin + end]
        if end > len(text) or text[start:end] != draft.quote:
            raise DocumentError(
                "The selection does not match the reading snapshot.",
                422,
                code="invalid_anchor",
            )
    else:
        if for_write:
            raise DocumentError(
                "Resolve the selection before saving it.", 422, code="invalid_anchor"
            )
        matches = _matches(text, draft, pdf=segment["kind"] == "page")
        if len(matches) != 1:
            resolution: Literal["ambiguous", "stale", "segment_only"] = (
                "ambiguous" if matches else "stale" if changed else "segment_only"
            )
            base.update(start=None, end=None)
            return Anchor(
                **base,
                resolution=resolution,
                position=None if changed else _position(segment, text),
            )
        start, end = matches[0]

    base.update(
        text_revision=snapshot.text_revision,
        start=start,
        end=end,
        quote=text[start:end],
        prefix=text[max(0, start - 64) : start] or None,
        suffix=text[end : end + 64] or None,
    )
    return Anchor(
        **base, resolution="exact", position=_position(segment, text, start, min(end, int(segment["end"]) - int(segment["start"])))
    )


def resolve_document_location(
    snapshot: DocumentText | None, document_id: UUID, quote: str
) -> Anchor | None:
    """Return a unique citation anchor, or None for document-level navigation.

    Callers authorize the document before invoking this resolver. Legacy chunk
    offsets refer to a different parser, so this function takes only evidence text.
    """
    if (
        snapshot is None
        or snapshot.document_id != document_id
        or snapshot.text_status != "ready"
        or not 1 <= len(quote) <= 2000
        or not quote.strip()
        or "\x00" in quote
    ):
        return None

    evidence = None
    for segment in snapshot.segments_json:
        draft = AnchorDraft(
            text_revision=snapshot.text_revision,
            segment_id=str(segment["id"]),
            quote=quote,
        )
        text = snapshot.canonical_text[int(segment["start"]) : int(segment["end"])]
        for start, end in _matches(text, draft, pdf=segment["kind"] == "page"):
            if evidence is not None:
                return None
            evidence = draft.model_copy(
                update={"start": start, "end": end, "quote": text[start:end]}
            )
    return resolve_anchor(snapshot, evidence) if evidence is not None else None
