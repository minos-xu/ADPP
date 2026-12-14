from uuid import UUID

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.models import Document, ProcessingTask
from app.services.document_access import DocumentScope, document_read_filter


def list_readable_documents(
    session: Session,
    actor_id: UUID,
    *,
    scope: DocumentScope,
    offset: int,
    limit: int,
    filename_query: str | None = None,
) -> tuple[list[Document], int]:
    filters = [document_read_filter(actor_id, scope)]
    if filename_query is not None:
        filters.append(
            col(Document.filename).icontains(filename_query, autoescape=True)
        )
    count = session.exec(
        select(func.count()).select_from(Document).where(*filters)
    ).one()
    documents = session.exec(
        select(Document)
        .where(*filters)
        .order_by(col(Document.created_at).desc(), col(Document.id).desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return list(documents), count


def get_readable_task(
    session: Session, task_id: UUID, actor_id: UUID
) -> tuple[ProcessingTask, Document] | None:
    row = session.exec(
        select(ProcessingTask, Document)
        .join(Document, col(ProcessingTask.document_id) == col(Document.id))
        .where(ProcessingTask.id == task_id, document_read_filter(actor_id))
    ).first()
    return (row[0], row[1]) if row is not None else None


def list_document_tasks(
    session: Session, document_id: UUID, actor_id: UUID, *, offset: int, limit: int
) -> tuple[list[ProcessingTask], int]:
    condition = (
        ProcessingTask.document_id == document_id,
        document_read_filter(actor_id),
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
