import logging
from dataclasses import dataclass
from uuid import UUID

from billiard.exceptions import SoftTimeLimitExceeded  # type: ignore[import-untyped]
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from app.core.celery_app import (
    PROCESS_DOCUMENT_TASK,
    celery_app,
    publish_processing_task,
)
from app.core.config import settings
from app.core.db import engine
from app.document_crud import lock_processing_pair
from app.document_schemas import ProcessingResult
from app.models import ProcessingStatus
from app.services.documents import DocumentError, storage_path
from app.services.llm import LLMError, TransientLLMError, summarize_document
from app.services.parsing import parse_document
from app.services.processing import (
    BROKER_FAILURE,
    PUBLISH_ERRORS,
    set_processing_state,
    transition_task,
)
from app.services.rag.indexing import IndexUpdate, prepare_index
from app.services.reading import store_processing_snapshot
from app.services.reading_text import extract_reading_text
from app.services.release_policy import PolicyDenied, model_actor

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkInput:
    storage_key: str
    content_type: str
    celery_id: UUID
    owner_id: UUID | None = None


def claim_document(task_id: UUID, attempt: int) -> WorkInput | None:
    with Session(engine) as session:
        pair = lock_processing_pair(session, task_id)
        if pair is None:
            return None
        document, task = pair
        if task.status != ProcessingStatus.PENDING or task.retry_count != attempt:
            return None

        work = WorkInput(
            document.storage_key,
            document.content_type,
            task.celery_task_id,
            document.owner_id,
        )
        set_processing_state(document, task, ProcessingStatus.RUNNING)
        session.commit()
        return work


def _finish(
    task_id: UUID,
    attempt: int,
    status: ProcessingStatus,
    *,
    error: str | None = None,
    result: dict[str, object] | None = None,
    rag_index: IndexUpdate | None = None,
) -> None:
    with Session(engine) as session:
        transition_task(
            session,
            task_id,
            attempt=attempt,
            expected=ProcessingStatus.RUNNING,
            status=status,
            error=error,
            result=result,
            rag_index=rag_index,
        )


def _schedule_retry(task_id: UUID, work: WorkInput, attempt: int, error: str) -> None:
    if attempt >= settings.PROCESSING_MAX_RETRIES:
        _finish(task_id, attempt, ProcessingStatus.FAILED, error=error)
        return

    with Session(engine) as session:
        changed = transition_task(
            session,
            task_id,
            attempt=attempt,
            expected=ProcessingStatus.RUNNING,
            status=ProcessingStatus.PENDING,
            error=error,
        )
    if not changed:
        return

    next_attempt = attempt + 1
    try:
        publish_processing_task(
            task_id, work.celery_id, attempt=next_attempt, countdown=2**next_attempt
        )
    except PUBLISH_ERRORS:
        logger.warning("Could not schedule retry for task %s", task_id)
        with Session(engine) as session:
            transition_task(
                session,
                task_id,
                attempt=next_attempt,
                expected=ProcessingStatus.PENDING,
                status=ProcessingStatus.FAILED,
                error=BROKER_FAILURE,
            )


def process_document(task_id: str, attempt: int = 0) -> None:
    identifier = UUID(task_id)
    work = claim_document(identifier, attempt)
    if work is None:
        return

    try:
        path = storage_path(work.storage_key)
        snapshot = extract_reading_text(path, work.content_type)
        if not store_processing_snapshot(identifier, attempt, snapshot):
            return
        summary_limit = settings.LLM_MAX_INPUT_CHARS
        index_enabled = settings.RAG_EMBEDDING_BACKEND != "disabled"
        extracted, extraction_truncated = parse_document(
            path, work.content_type, summary_limit
        )
        text = extracted[:summary_limit].strip()
        truncated = extraction_truncated or len(extracted) > summary_limit
        with model_actor(work.owner_id, "document:summary", identifier):
            summary = (
                summarize_document(text, task_id=identifier, attempt=attempt)
                if settings.LLM_VALIDATION_RUN_ID is not None
                else summarize_document(text)
            )
        result = ProcessingResult(
            **summary.model_dump(),
            input_characters=len(text),
            input_truncated=truncated,
            llm=summary.model_response,
        )
        rag_index = prepare_index(snapshot) if index_enabled else None
    except TransientLLMError as exc:
        _schedule_retry(identifier, work, attempt, str(exc))
    except PolicyDenied as exc:
        _finish(identifier, attempt, ProcessingStatus.FAILED, error=exc.code)
    except (DocumentError, LLMError) as exc:
        _finish(identifier, attempt, ProcessingStatus.FAILED, error=str(exc))
    except SoftTimeLimitExceeded:
        _finish(
            identifier, attempt, ProcessingStatus.FAILED, error="Processing timed out."
        )
    except Exception as exc:
        logger.error("Processing task %s failed: %s", identifier, type(exc).__name__)
        _finish(
            identifier,
            attempt,
            ProcessingStatus.FAILED,
            error="Unexpected processing error.",
        )
        raise RuntimeError("Unexpected processing error.") from None
    else:
        try:
            _finish(
                identifier,
                attempt,
                ProcessingStatus.SUCCEEDED,
                result=result.model_dump(),
                rag_index=rag_index,
            )
        except SQLAlchemyError:
            if rag_index is None:
                raise
            logger.warning("RAG index transaction failed for task %s", identifier)
            _finish(
                identifier,
                attempt,
                ProcessingStatus.SUCCEEDED,
                result=result.model_dump(),
                rag_index=IndexUpdate(error="Could not persist the RAG index."),
            )


process_document_task = celery_app.task(name=PROCESS_DOCUMENT_TASK)(process_document)
