"""Private notes on documents the actor can currently read."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, func
from sqlmodel import Session, col, select

from app.models import Document, DocumentNote, DocumentText, get_datetime_utc
from app.note_schemas import (
    Anchor,
    AnchorDraft,
    NoteCreate,
    NotePublic,
    NotesPublic,
    NoteUpdate,
)
from app.services.anchors import resolve_anchor
from app.services.document_access import (
    document_read_filter,
    get_active_actor,
    get_readable_document,
)
from app.services.documents import DocumentError


def _public(note: DocumentNote, revision: str | None) -> NotePublic:
    anchor = Anchor.model_validate(note.anchor_json)
    if anchor.text_revision != revision:
        anchor = anchor.model_copy(update={"resolution": "stale", "position": None})
    return NotePublic(
        id=note.id,
        document_id=note.document_id,
        selected_text=note.selected_text,
        note_content=note.note_content,
        anchor=anchor,
        created_at=note.created_at,
        updated_at=note.updated_at,
    )


def _visible_notes(
    actor_id: UUID, document_id: UUID
) -> tuple[ColumnElement[bool], ...]:
    return (
        col(DocumentNote.owner_id) == actor_id,
        col(DocumentNote.document_id) == document_id,
        document_read_filter(actor_id),
    )


def list_notes(
    session: Session, actor_id: UUID, document_id: UUID, offset: int, limit: int
) -> NotesPublic:
    get_readable_document(session, document_id, actor_id)
    filters = _visible_notes(actor_id, document_id)
    count = session.exec(
        select(func.count()).select_from(DocumentNote).join(Document).where(*filters)
    ).one()
    rows = session.exec(
        select(DocumentNote, DocumentText.text_revision)
        .select_from(DocumentNote)
        .join(Document, col(Document.id) == col(DocumentNote.document_id))
        .outerjoin(DocumentText, col(DocumentText.document_id) == col(Document.id))
        .where(*filters)
        .order_by(col(DocumentNote.created_at).desc(), col(DocumentNote.id).desc())
        .offset(offset)
        .limit(limit)
    )
    return NotesPublic(
        data=[_public(note, revision) for note, revision in rows], count=count
    )


def get_note(
    session: Session, actor_id: UUID, document_id: UUID, note_id: UUID
) -> NotePublic:
    row = session.exec(
        select(DocumentNote, DocumentText.text_revision)
        .select_from(DocumentNote)
        .join(Document, col(Document.id) == col(DocumentNote.document_id))
        .outerjoin(DocumentText, col(DocumentText.document_id) == col(Document.id))
        .where(*_visible_notes(actor_id, document_id), DocumentNote.id == note_id)
    ).first()
    if row is None:
        raise DocumentError("Note not found.", 404, code="not_found")
    return _public(*row)


def locate(
    session: Session, actor_id: UUID, document_id: UUID, draft: AnchorDraft
) -> Anchor:
    snapshot = session.exec(
        select(DocumentText)
        .join(Document)
        .where(Document.id == document_id, document_read_filter(actor_id))
    ).first()
    if snapshot is None:
        get_readable_document(session, document_id, actor_id)
    return resolve_anchor(snapshot, draft)


def _lock_document(session: Session, actor_id: UUID, document_id: UUID) -> None:
    get_active_actor(session, actor_id, lock=True)
    get_readable_document(session, document_id, actor_id, lock=True)


def _owned_note(
    session: Session, actor_id: UUID, document_id: UUID, note_id: UUID
) -> DocumentNote:
    _lock_document(session, actor_id, document_id)
    note = session.exec(
        select(DocumentNote)
        .where(
            DocumentNote.id == note_id,
            DocumentNote.document_id == document_id,
            DocumentNote.owner_id == actor_id,
        )
        .execution_options(populate_existing=True)
    ).first()
    if note is None:
        raise DocumentError("Note not found.", 404, code="not_found")
    return note


def create_note(
    session: Session, actor_id: UUID, document_id: UUID, body: NoteCreate
) -> NotePublic:
    _lock_document(session, actor_id, document_id)
    snapshot = session.get(DocumentText, document_id, populate_existing=True)
    anchor = resolve_anchor(snapshot, body.anchor, for_write=True)
    note = DocumentNote(
        owner_id=actor_id,
        document_id=document_id,
        note_content=body.note_content,
        selected_text=anchor.quote,
        anchor_json=anchor.model_dump(mode="json"),
    )
    session.add(note)
    result = _public(note, anchor.text_revision)
    session.commit()
    return result


def update_note(
    session: Session, actor_id: UUID, document_id: UUID, note_id: UUID, body: NoteUpdate
) -> NotePublic:
    note = _owned_note(session, actor_id, document_id, note_id)
    if body.expected_updated_at != note.updated_at:
        raise DocumentError(
            "The note changed. Reload it before saving.", 409, code="note_conflict"
        )
    snapshot = session.get(DocumentText, document_id, populate_existing=True)
    if body.anchor is not None:
        anchor = resolve_anchor(snapshot, body.anchor, for_write=True)
        note.selected_text = anchor.quote
        note.anchor_json = anchor.model_dump(mode="json")
    if body.note_content is not None:
        note.note_content = body.note_content
    note.updated_at = max(
        get_datetime_utc(), note.updated_at + timedelta(microseconds=1)
    )
    result = _public(note, snapshot.text_revision if snapshot else None)
    session.commit()
    return result


def delete_note(
    session: Session, actor_id: UUID, document_id: UUID, note_id: UUID
) -> None:
    session.delete(_owned_note(session, actor_id, document_id, note_id))
    session.commit()
