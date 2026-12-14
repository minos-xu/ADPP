from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.deps import CurrentUser, SessionDep
from app.reading_schemas import (
    ReadingContent,
    ReadingPosition,
    ReadingState,
    WorkspaceDocuments,
)
from app.services import reading
from app.services.documents import DocumentError

router = APIRouter(tags=["reading"])


@router.get("/documents/{document_id}/content")
def content(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    revision: Annotated[str | None, Query(pattern=r"^[0-9a-f]{64}$")] = None,
    segment_id: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
) -> ReadingContent:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return reading.read_content(
            session, current_user.id, document_id, offset, limit, revision, segment_id
        )
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.put("/documents/{document_id}/pin")
def pin(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> ReadingState:
    try:
        return reading.set_pin(session, current_user.id, document_id, True)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.delete("/documents/{document_id}/pin")
def unpin(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> ReadingState:
    try:
        return reading.set_pin(session, current_user.id, document_id, False)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/documents/{document_id}/open")
def open_document(
    session: SessionDep, current_user: CurrentUser, document_id: UUID
) -> ReadingState:
    try:
        return reading.open_document(session, current_user.id, document_id)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.patch("/documents/{document_id}/reading-position")
def position(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    body: ReadingPosition,
) -> ReadingState:
    try:
        return reading.save_position(session, current_user.id, document_id, body)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/workspace/documents")
def workspace(
    session: SessionDep,
    current_user: CurrentUser,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    pinned_offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkspaceDocuments:
    response.headers["Cache-Control"] = "private, no-store"
    return reading.workspace_documents(session, current_user.id, limit, pinned_offset)
