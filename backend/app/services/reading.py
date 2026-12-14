"""Short transactions for reading snapshots and per-user document state."""

from typing import cast
from uuid import UUID

from sqlalchemy import Table, inspect
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, col, select

from app.core.db import engine
from app.document_crud import lock_processing_pair
from app.document_schemas import DocumentPublic
from app.models import (
    Document,
    DocumentText,
    ProcessingStatus,
    UserDocument,
    get_datetime_utc,
)
from app.reading_schemas import (
    ReadingContent,
    ReadingPosition,
    ReadingSegment,
    ReadingState,
    WorkspaceDocument,
    WorkspaceDocuments,
)
from app.services.document_access import (
    document_read_filter,
    get_active_actor,
    get_readable_document,
)
from app.services.documents import DocumentError
from app.services.reading_text import TextSnapshot


def save_snapshot(session: Session, document: Document, snapshot: TextSnapshot) -> None:
    """Caller holds the document lock. Retain usable text on a failed re-extraction."""
    existing = session.get(DocumentText, document.id, populate_existing=True)
    if existing and (
        existing.text_revision == snapshot.revision
        or (snapshot.status == "failed" and existing.text_status != "failed")
    ):
        return
    if existing and document.index_generation and document.rag_index_status == "ready":
        document.index_generation += 1
        document.rag_index_status = "not_indexed"
        document.rag_index_truncated = False
    row = existing or DocumentText(document_id=document.id)
    row.text_revision = snapshot.revision
    row.canonical_text = snapshot.text
    row.segments_json = snapshot.segments
    row.text_status = snapshot.status
    row.truncated = snapshot.truncated
    row.page_count = snapshot.page_count
    row.updated_at = get_datetime_utc()
    session.add(row)


def store_processing_snapshot(
    task_id: UUID, attempt: int, snapshot: TextSnapshot
) -> bool:
    with Session(engine) as session:
        pair = lock_processing_pair(session, task_id)
        if pair is None:
            return False
        document, task = pair
        if task.status != ProcessingStatus.RUNNING or task.retry_count != attempt:
            return False
        save_snapshot(session, document, snapshot)
        session.commit()
        return True


def read_content(
    session: Session,
    actor_id: UUID,
    document_id: UUID,
    offset: int,
    limit: int,
    revision: str | None,
    segment_id: str | None = None,
) -> ReadingContent:
    document = get_readable_document(session, document_id, actor_id)
    row = session.get(DocumentText, document_id)
    if row is None:
        if revision is not None:
            raise DocumentError("Reading revision changed. Reload the document.", 409)
        pending = document.status in {
            ProcessingStatus.PENDING,
            ProcessingStatus.RUNNING,
        }
        return ReadingContent(
            document_id=document_id, status="pending" if pending else "unavailable"
        )
    if revision is not None and revision != row.text_revision:
        raise DocumentError("Reading revision changed. Reload the document.", 409)

    if segment_id is not None and offset != 0:
        raise DocumentError("Supply an offset or a segment.", 422)
    selected = row.segments_json[offset : offset + limit]
    if segment_id is not None:
        selected = [meta for meta in row.segments_json if meta["id"] == segment_id]
        if not selected:
            raise DocumentError("Reading segment does not exist.", 422)
    segments = []
    size = 0
    for meta in selected:
        text = row.canonical_text[int(meta["start"]) : int(meta["end"])]
        size += len(text)
        if size > 32_000:
            break
        segment = ReadingSegment.model_validate({**meta, "text": text})
        if segment.kind == "table_row":
            segment.cells = text.split("\t")
        segments.append(segment)
    end = offset + len(segments)
    return ReadingContent.model_validate(
        {
            "document_id": document_id,
            "text_revision": row.text_revision,
            "status": row.text_status,
            "truncated": row.truncated,
            "page_count": row.page_count,
            "segments": segments,
            "next_offset": end
            if segment_id is None and end < len(row.segments_json)
            else None,
        }
    )


def _lock_readable(session: Session, actor_id: UUID, document_id: UUID) -> None:
    get_active_actor(session, actor_id, lock=True)
    get_readable_document(session, document_id, actor_id, lock=True)


def _upsert(
    session: Session, actor_id: UUID, document_id: UUID, values: dict[str, object]
) -> ReadingState:
    table = cast(Table, inspect(UserDocument).local_table)
    statement = insert(table).values(
        user_id=actor_id, document_id=document_id, is_pinned=False
    )
    returning = (
        statement.values(**values)
        .on_conflict_do_update(
            index_elements=[table.c.user_id, table.c.document_id], set_=values
        )
        .returning(*table.c)
    )
    row = session.connection().execute(returning).mappings().one()
    state = ReadingState.model_validate(row)
    session.commit()
    return state


def set_pin(
    session: Session, actor_id: UUID, document_id: UUID, pinned: bool
) -> ReadingState:
    _lock_readable(session, actor_id, document_id)
    existing = session.get(UserDocument, (actor_id, document_id))
    if existing and existing.is_pinned == pinned:
        return ReadingState.model_validate(existing)
    if not pinned and existing is None:
        return ReadingState(
            document_id=document_id,
            is_pinned=False,
            pinned_at=None,
            last_opened_at=None,
            last_position=None,
        )
    return _upsert(
        session,
        actor_id,
        document_id,
        {"is_pinned": pinned, "pinned_at": get_datetime_utc() if pinned else None},
    )


def open_document(session: Session, actor_id: UUID, document_id: UUID) -> ReadingState:
    _lock_readable(session, actor_id, document_id)
    return _upsert(
        session, actor_id, document_id, {"last_opened_at": get_datetime_utc()}
    )


def save_position(
    session: Session, actor_id: UUID, document_id: UUID, position: ReadingPosition
) -> ReadingState:
    _lock_readable(session, actor_id, document_id)
    snapshot = session.get(DocumentText, document_id)
    if snapshot is None or snapshot.text_revision != position.revision:
        raise DocumentError("Reading revision changed. Reload the document.", 409)
    if position.page is not None:
        valid = snapshot.page_count is not None and position.page <= snapshot.page_count
    else:
        valid = snapshot.page_count is None and any(
            meta["id"] == position.segment_id for meta in snapshot.segments_json
        )
    if not valid:
        raise DocumentError("Reading position does not exist.", 422)
    return _upsert(
        session, actor_id, document_id, {"last_position": position.model_dump()}
    )


def workspace_documents(
    session: Session, actor_id: UUID, limit: int, pinned_offset: int = 0
) -> WorkspaceDocuments:
    base = (
        select(UserDocument, Document)
        .join(Document, col(UserDocument.document_id) == col(Document.id))
        .where(UserDocument.user_id == actor_id, document_read_filter(actor_id))
    )
    pinned = session.exec(
        base.where(col(UserDocument.is_pinned).is_(True))
        .order_by(col(UserDocument.pinned_at).desc(), col(Document.id))
        .offset(pinned_offset)
        .limit(limit)
    ).all()
    recent = session.exec(
        base.where(
            col(UserDocument.is_pinned).is_(False),
            col(UserDocument.last_opened_at).is_not(None),
        )
        .order_by(col(UserDocument.last_opened_at).desc(), col(Document.id))
        .limit(limit)
    ).all()
    return WorkspaceDocuments(
        pinned=[
            WorkspaceDocument(
                document=DocumentPublic.from_document(doc),
                state=ReadingState.model_validate(state),
            )
            for state, doc in pinned
        ],
        recent=[
            WorkspaceDocument(
                document=DocumentPublic.from_document(doc),
                state=ReadingState.model_validate(state),
            )
            for state, doc in recent
        ],
    )
