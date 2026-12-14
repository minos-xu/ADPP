"""Transaction boundaries for uploads, submissions and task state changes."""

import logging
from typing import BinaryIO
from uuid import UUID

from kombu.exceptions import KombuError
from redis.exceptions import RedisError
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from app.core.celery_app import publish_processing_task
from app.core.config import settings
from app.document_crud import lock_processing_pair
from app.document_schemas import TaskSubmitted
from app.models import (
    Document,
    DocumentVisibility,
    ProcessingStatus,
    ProcessingTask,
    get_datetime_utc,
)
from app.services.document_access import (
    get_active_actor,
    require_document_maintenance,
    require_upload_visibility,
)
from app.services.documents import DocumentError, discard_file, save_upload
from app.services.rag.indexing import IndexUpdate, apply_index_update

logger = logging.getLogger(__name__)
PUBLISH_ERRORS = (KombuError, RedisError, OSError)
BROKER_FAILURE = "Could not send the task to the message broker."


def set_processing_state(
    document: Document,
    task: ProcessingTask,
    status: ProcessingStatus,
    *,
    error: str | None = None,
    result: dict[str, object] | None = None,
) -> None:
    now = get_datetime_utc()
    document.status = task.status = status.value
    document.updated_at = now
    task.error_message = error
    task.result_json = result
    if status == ProcessingStatus.RUNNING and task.started_at is None:
        task.started_at = now
    if status in {ProcessingStatus.SUCCEEDED, ProcessingStatus.FAILED}:
        task.completed_at = now


def transition_task(
    session: Session,
    task_id: UUID,
    *,
    attempt: int,
    expected: ProcessingStatus,
    status: ProcessingStatus,
    error: str | None = None,
    result: dict[str, object] | None = None,
    rag_index: IndexUpdate | None = None,
) -> bool:
    pair = lock_processing_pair(session, task_id)
    if pair is None:
        return False
    document, task = pair
    if task.status != expected or task.retry_count != attempt:
        return False

    if status == ProcessingStatus.PENDING:
        task.retry_count += 1
    set_processing_state(document, task, status, error=error, result=result)
    if rag_index is not None:
        apply_index_update(session, document, rag_index)
    session.commit()
    return True


def _queue_committed_task(
    session: Session, task_id: UUID, document_id: UUID, celery_id: UUID
) -> TaskSubmitted:
    status = ProcessingStatus.PENDING
    try:
        publish_processing_task(task_id, celery_id)
    except PUBLISH_ERRORS:
        logger.warning("Could not publish processing task %s", task_id)
        if transition_task(
            session,
            task_id,
            attempt=0,
            expected=ProcessingStatus.PENDING,
            status=ProcessingStatus.FAILED,
            error=BROKER_FAILURE,
        ):
            status = ProcessingStatus.FAILED
        else:
            # The broker may have accepted the message before the client timed out.
            task = session.get(ProcessingTask, task_id)
            if task is not None:
                status = ProcessingStatus(task.status)
    return TaskSubmitted(document_id=document_id, task_id=task_id, status=status)


def create_document(
    session: Session,
    owner_id: UUID,
    upload: BinaryIO,
    filename: str | None,
    *,
    visibility: DocumentVisibility = DocumentVisibility.PRIVATE,
) -> TaskSubmitted:
    visibility = DocumentVisibility(visibility)
    require_upload_visibility(get_active_actor(session, owner_id), visibility)
    stored = save_upload(upload, filename)
    document = Document(
        owner_id=owner_id,
        visibility=visibility.value,
        filename=stored.filename,
        storage_key=stored.storage_key,
        content_type=stored.content_type,
        file_size=stored.file_size,
    )
    task = ProcessingTask(document_id=document.id)
    task_id, document_id, celery_id = task.id, document.id, task.celery_task_id
    try:
        # Serialize with account deletion and recheck the role after file I/O.
        require_upload_visibility(
            get_active_actor(
                session, owner_id, lock=True, exclusive=settings.RELEASE_GUARDS_ENABLED
            ),
            visibility,
        )
        if settings.RELEASE_GUARDS_ENABLED:
            occupied = session.exec(
                select(func.coalesce(func.sum(Document.file_size), 0)).where(
                    Document.owner_id == owner_id
                )
            ).one()
            if occupied + stored.file_size > settings.UPLOAD_MAX_TOTAL_BYTES:
                raise DocumentError("Document storage quota exceeded.", 413)
        session.add(document)
        session.flush()
        session.add(task)
        session.commit()
    except (DocumentError, SQLAlchemyError):
        session.rollback()
        discard_file(stored.storage_key)
        raise
    return _queue_committed_task(session, task_id, document_id, celery_id)


def retry_document(
    session: Session, owner_id: UUID, document_id: UUID
) -> TaskSubmitted:
    document = require_document_maintenance(session, document_id, owner_id, lock=True)
    if document.status != ProcessingStatus.FAILED:
        raise DocumentError("Only failed documents can be retried.", 409)

    task = ProcessingTask(document_id=document_id)
    task_id, celery_id = task.id, task.celery_task_id
    set_processing_state(document, task, ProcessingStatus.PENDING)
    session.add(task)
    session.commit()
    return _queue_committed_task(session, task_id, document_id, celery_id)


def delete_document(session: Session, owner_id: UUID, document_id: UUID) -> None:
    document = require_document_maintenance(session, document_id, owner_id, lock=True)
    if document.status == ProcessingStatus.RUNNING:
        raise DocumentError("Cannot delete a document while it is running.", 409)

    key = document.storage_key
    session.delete(document)
    session.commit()
    discard_file(key)
