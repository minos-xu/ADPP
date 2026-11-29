"""Transaction boundaries for uploads, submissions and task state changes."""

import logging
from typing import BinaryIO
from uuid import UUID

from kombu.exceptions import KombuError
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from app.core.celery_app import publish_processing_task
from app.document_crud import get_owned_document, lock_processing_pair
from app.document_schemas import TaskSubmitted
from app.models import Document, ProcessingStatus, ProcessingTask, get_datetime_utc
from app.services.documents import DocumentError, discard_file, save_upload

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
) -> TaskSubmitted:
    stored = save_upload(upload, filename)
    document = Document(
        owner_id=owner_id,
        filename=stored.filename,
        storage_key=stored.storage_key,
        content_type=stored.content_type,
        file_size=stored.file_size,
    )
    task = ProcessingTask(document_id=document.id)
    task_id, document_id, celery_id = task.id, document.id, task.celery_task_id
    try:
        session.add(document)
        session.flush()
        session.add(task)
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        discard_file(stored.storage_key)
        raise
    return _queue_committed_task(session, task_id, document_id, celery_id)


def retry_document(
    session: Session, owner_id: UUID, document_id: UUID
) -> TaskSubmitted:
    document = get_owned_document(session, document_id, owner_id, lock=True)
    if document is None:
        raise DocumentError("Document not found.", 404)
    if document.status != ProcessingStatus.FAILED:
        raise DocumentError("Only failed documents can be retried.", 409)

    task = ProcessingTask(document_id=document_id)
    task_id, celery_id = task.id, task.celery_task_id
    set_processing_state(document, task, ProcessingStatus.PENDING)
    session.add(task)
    session.commit()
    return _queue_committed_task(session, task_id, document_id, celery_id)


def delete_document(session: Session, owner_id: UUID, document_id: UUID) -> None:
    document = get_owned_document(session, document_id, owner_id, lock=True)
    if document is None:
        raise DocumentError("Document not found.", 404)
    if document.status == ProcessingStatus.RUNNING:
        raise DocumentError("Cannot delete a document while it is running.", 409)

    key = document.storage_key
    session.delete(document)
    session.commit()
    discard_file(key)
