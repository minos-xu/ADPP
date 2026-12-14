from uuid import UUID

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser, SessionDep
from app.document_crud import get_readable_task
from app.document_schemas import TaskPublic
from app.services.document_access import can_maintain_document

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("/{task_id}", response_model=TaskPublic)
def get_task(
    session: SessionDep, current_user: CurrentUser, task_id: UUID
) -> TaskPublic:
    match = get_readable_task(session, task_id, current_user.id)
    if match is None:
        raise HTTPException(status_code=404, detail="Processing task not found.")
    task, document = match
    return TaskPublic.from_task(
        task,
        visibility=document.visibility,
        can_maintain=can_maintain_document(current_user, document),
    )
