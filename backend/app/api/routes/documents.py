from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import CurrentUser, SessionDep
from app.document_crud import (
    get_owned_document,
    list_document_tasks,
    list_owned_documents,
)
from app.document_schemas import (
    DocumentPublic,
    DocumentsPublic,
    TaskPublic,
    TasksPublic,
    TaskSubmitted,
)
from app.models import Document
from app.services import processing
from app.services.documents import DocumentError, storage_path

router = APIRouter(prefix="/documents", tags=["documents"])
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]


def _owned_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> Document:
    document = get_owned_document(session, document_id, current_user.id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return document


@router.post("/upload", response_model=TaskSubmitted, status_code=202)
def upload_document(
    session: SessionDep, current_user: CurrentUser, file: Annotated[UploadFile, File()]
) -> TaskSubmitted:
    try:
        return processing.create_document(
            session, current_user.id, file.file, file.filename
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
) -> DocumentsPublic:
    documents, count = list_owned_documents(
        session, current_user.id, offset=offset, limit=limit
    )
    return DocumentsPublic(
        data=[
            DocumentPublic.model_validate(row, from_attributes=True)
            for row in documents
        ],
        count=count,
    )


@router.get("/{document_id}", response_model=DocumentPublic)
def get_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> Document:
    return _owned_document(session, current_user, document_id)


@router.get("/{document_id}/download", response_class=FileResponse)
def download_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> FileResponse:
    document = _owned_document(session, current_user, document_id)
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
        headers={"X-Content-Type-Options": "nosniff"},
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
    _owned_document(session, current_user, document_id)
    tasks, count = list_document_tasks(
        session, document_id, current_user.id, offset=offset, limit=limit
    )
    return TasksPublic(
        data=[TaskPublic.model_validate(row, from_attributes=True) for row in tasks],
        count=count,
    )


@router.post("/{document_id}/retry", response_model=TaskSubmitted, status_code=202)
def retry_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> TaskSubmitted:
    try:
        return processing.retry_document(session, current_user.id, document_id)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
