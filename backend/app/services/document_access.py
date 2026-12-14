"""Shared document authorization for authenticated API users and the reindex CLI."""

from enum import Enum
from uuid import UUID

from sqlalchemy import ColumnElement, and_, or_
from sqlmodel import Session, col, select

from app.models import Document, DocumentVisibility, User
from app.services.documents import DocumentError


class DocumentScope(str, Enum):
    ALL = "all"
    PRIVATE = "private"
    PUBLIC = "public"


def document_read_filter(
    actor_id: UUID, scope: DocumentScope = DocumentScope.ALL
) -> ColumnElement[bool]:
    active = (
        select(User.id)
        .where(User.id == actor_id, col(User.is_active).is_(True))
        .exists()
    )
    private = and_(
        col(Document.visibility) == DocumentVisibility.PRIVATE.value,
        col(Document.owner_id) == actor_id,
    )
    public = col(Document.visibility) == DocumentVisibility.PUBLIC.value
    if scope == DocumentScope.PRIVATE:
        return and_(active, private)
    if scope == DocumentScope.PUBLIC:
        return and_(active, public)
    return and_(active, or_(private, public))


def readable_document_ids(
    session: Session, actor_id: UUID, scope: DocumentScope, document_ids: set[UUID]
) -> set[UUID]:
    return set(
        session.exec(
            select(Document.id).where(
                document_read_filter(actor_id, scope),
                col(Document.id).in_(document_ids),
            )
        ).all()
    )


def get_readable_document(
    session: Session, document_id: UUID, actor_id: UUID, *, lock: bool = False
) -> Document:
    statement = select(Document).where(
        Document.id == document_id, document_read_filter(actor_id)
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    document = session.exec(statement).first()
    if document is None:
        raise DocumentError("Document not found.", 404)
    return document


def get_active_actor(
    session: Session,
    actor_id: UUID,
    *,
    lock: bool = False,
    exclusive: bool = False,
) -> User:
    statement = (
        select(User)
        .where(User.id == actor_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        # A role update or account deletion must wait until the document write commits.
        statement = statement.with_for_update(read=not exclusive)
    actor = session.exec(statement).first()
    if actor is None:
        raise DocumentError("User not found", 404)
    if not actor.is_active:
        raise DocumentError("Inactive user", 400)
    return actor


def require_upload_visibility(actor: User, visibility: DocumentVisibility) -> None:
    if visibility == DocumentVisibility.PUBLIC and (
        not actor.is_active or not actor.is_superuser
    ):
        raise DocumentError("Only administrators can upload public documents.", 403)


def can_maintain_document(actor: User, document: Document) -> bool:
    if not actor.is_active:
        return False
    if document.visibility == DocumentVisibility.PUBLIC:
        return actor.is_superuser
    return (
        document.visibility == DocumentVisibility.PRIVATE
        and document.owner_id == actor.id
    )


def require_document_maintenance(
    session: Session, document_id: UUID, actor_id: UUID, *, lock: bool = False
) -> Document:
    actor = get_active_actor(session, actor_id, lock=lock)
    document = get_readable_document(session, document_id, actor_id, lock=lock)
    if not can_maintain_document(actor, document):
        raise DocumentError("Only administrators can maintain public documents.", 403)
    return document
