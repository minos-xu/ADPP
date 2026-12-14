from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.document_crud import list_document_tasks, list_readable_documents
from app.document_schemas import (
    DocumentPublic,
    DocumentsPublic,
    TaskPublic,
    TasksPublic,
    TaskSubmitted,
)
from app.models import Document, DocumentVisibility
from app.services import processing
from app.services.document_access import (
    DocumentScope,
    can_maintain_document,
    get_readable_document,
    require_upload_visibility,
)
from app.services.documents import DocumentError, storage_path
from app.services.release_policy import check_rate

router = APIRouter(prefix="/documents", tags=["documents"])
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]


def _readable_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> Document:
    try:
        return get_readable_document(session, document_id, current_user.id)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/upload", response_model=TaskSubmitted, status_code=202)
def upload_document(
    session: SessionDep,
    current_user: CurrentUser,
    file: Annotated[UploadFile, File()],
    visibility: Annotated[DocumentVisibility, Form()] = DocumentVisibility.PRIVATE,
) -> TaskSubmitted:
    try:
        require_upload_visibility(current_user, visibility)
        check_rate(
            "upload",
            str(current_user.id),
            (settings.UPLOAD_PER_MINUTE, 60),
            (settings.UPLOAD_PER_DAY, 86400),
        )
        return processing.create_document(
            session, current_user.id, file.file, file.filename, visibility=visibility
        )
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail="Could not store the document."
        ) from exc


@router.get("", response_model=DocumentsPublic)
def list_documents(
    session: SessionDep,
    current_user: CurrentUser,
    offset: Offset = 0,
    limit: Limit = 20,
    scope: DocumentScope = DocumentScope.PRIVATE,
    q: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
) -> DocumentsPublic:
    documents, count = list_readable_documents(
        session,
        current_user.id,
        scope=scope,
        offset=offset,
        limit=limit,
        filename_query=q,
    )
    return DocumentsPublic(
        data=[DocumentPublic.from_document(row) for row in documents], count=count
    )


@router.get("/{document_id}", response_model=DocumentPublic)
def get_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> DocumentPublic:
    return DocumentPublic.from_document(
        _readable_document(session, current_user, document_id)
    )


@router.get("/{document_id}/download", response_class=FileResponse)
def download_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> FileResponse:
    document = _readable_document(session, current_user, document_id)
    try:
        path = storage_path(document.storage_key)
    except DocumentError as exc:
        raise HTTPException(status_code=404, detail="Document file not found.") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Document file not found.")
    return FileResponse(
        path,
        filename=document.filename,
        media_type=document.content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{document_id}", status_code=204)
def delete_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> Response:
    try:
        processing.delete_document(session, current_user.id, document_id)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return Response(status_code=204)


@router.get("/{document_id}/history", response_model=TasksPublic)
def get_document_history(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    offset: Offset = 0,
    limit: Limit = 20,
) -> TasksPublic:
    document = _readable_document(session, current_user, document_id)
    can_maintain = can_maintain_document(current_user, document)
    tasks, count = list_document_tasks(
        session, document_id, current_user.id, offset=offset, limit=limit
    )
    return TasksPublic(
        data=[
            TaskPublic.from_task(
                row, visibility=document.visibility, can_maintain=can_maintain
            )
            for row in tasks
        ],
        count=count,
    )


@router.post("/{document_id}/retry", response_model=TaskSubmitted, status_code=202)
def retry_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> TaskSubmitted:
    try:
        check_rate(
            "retry",
            str(current_user.id),
            (settings.UPLOAD_PER_MINUTE, 60),
            (settings.UPLOAD_PER_DAY, 86400),
        )
        return processing.retry_document(session, current_user.id, document_id)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
