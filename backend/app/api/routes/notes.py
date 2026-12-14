from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.deps import CurrentUser, SessionDep
from app.note_schemas import (
    Anchor,
    AnchorDraft,
    NoteCreate,
    NotePublic,
    NotesPublic,
    NoteUpdate,
)
from app.services import notes
from app.services.documents import DocumentError

router = APIRouter(prefix="/documents/{document_id}", tags=["notes"])
PRIVATE_HEADERS = {"Cache-Control": "private, no-store"}


@contextmanager
def _private_response(response: Response) -> Iterator[None]:
    response.headers.update(PRIVATE_HEADERS)
    try:
        yield
    except DocumentError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={
                "code": exc.code
                or ("not_found" if exc.status_code == 404 else "invalid_request"),
                "message": str(exc),
            },
            headers=PRIVATE_HEADERS,
        ) from exc


@router.post("/locations/resolve")
def resolve_location(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    body: AnchorDraft,
    response: Response,
) -> Anchor:
    with _private_response(response):
        return notes.locate(session, current_user.id, document_id, body)


@router.get("/notes")
def list_notes(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> NotesPublic:
    with _private_response(response):
        return notes.list_notes(session, current_user.id, document_id, offset, limit)


@router.post("/notes", status_code=201)
def create_note(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    body: NoteCreate,
    response: Response,
) -> NotePublic:
    with _private_response(response):
        return notes.create_note(session, current_user.id, document_id, body)


@router.get("/notes/{note_id}")
def get_note(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    note_id: UUID,
    response: Response,
) -> NotePublic:
    with _private_response(response):
        return notes.get_note(session, current_user.id, document_id, note_id)


@router.patch("/notes/{note_id}")
def update_note(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    note_id: UUID,
    body: NoteUpdate,
    response: Response,
) -> NotePublic:
    with _private_response(response):
        return notes.update_note(session, current_user.id, document_id, note_id, body)


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    note_id: UUID,
    response: Response,
) -> None:
    with _private_response(response):
        notes.delete_note(session, current_user.id, document_id, note_id)
