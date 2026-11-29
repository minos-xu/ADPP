from uuid import UUID

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.models import Document, ProcessingTask


def get_owned_document(
    session: Session, document_id: UUID, owner_id: UUID, *, lock: bool = False
) -> Document | None:
    statement = select(Document).where(
        Document.id == document_id, Document.owner_id == owner_id
    )
    if lock:
        statement = statement.with_for_update()
    return session.exec(statement).first()


def list_owned_documents(
    session: Session, owner_id: UUID, *, offset: int, limit: int
) -> tuple[list[Document], int]:
    owner_filter = Document.owner_id == owner_id
    count = session.exec(
        select(func.count()).select_from(Document).where(owner_filter)
    ).one()
    documents = session.exec(
        select(Document)
        .where(owner_filter)
        .order_by(col(Document.created_at).desc(), col(Document.id).desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return list(documents), count


def get_owned_task(
    session: Session, task_id: UUID, owner_id: UUID
) -> ProcessingTask | None:
    return session.exec(
        select(ProcessingTask)
        .join(Document, col(ProcessingTask.document_id) == col(Document.id))
        .where(ProcessingTask.id == task_id, Document.owner_id == owner_id)
    ).first()


def list_document_tasks(
    session: Session, document_id: UUID, owner_id: UUID, *, offset: int, limit: int
) -> tuple[list[ProcessingTask], int]:
    condition = (
        ProcessingTask.document_id == document_id,
        Document.owner_id == owner_id,
    )
    join_on = col(ProcessingTask.document_id) == col(Document.id)
    count = session.exec(
        select(func.count())
        .select_from(ProcessingTask)
        .join(Document, join_on)
        .where(*condition)
    ).one()
    tasks = session.exec(
        select(ProcessingTask)
        .join(Document, join_on)
        .where(*condition)
        .order_by(col(ProcessingTask.created_at).desc(), col(ProcessingTask.id).desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return list(tasks), count


def lock_processing_pair(
    session: Session, task_id: UUID
) -> tuple[Document, ProcessingTask] | None:
    """Every state change locks the document before reading or changing the task."""
    document_id = session.exec(
        select(ProcessingTask.document_id).where(ProcessingTask.id == task_id)
    ).first()
    if document_id is None:
        return None
    document = session.exec(
        select(Document)
        .where(Document.id == document_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if document is None:
        return None
    task = session.exec(
        select(ProcessingTask)
        .where(ProcessingTask.id == task_id)
        .execution_options(populate_existing=True)
    ).first()
    return (document, task) if task is not None else None
