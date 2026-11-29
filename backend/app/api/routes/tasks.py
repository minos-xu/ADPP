from uuid import UUID

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser, SessionDep
from app.document_crud import get_owned_task
from app.document_schemas import TaskPublic
from app.models import ProcessingTask

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("/{task_id}", response_model=TaskPublic)
def get_task(
    session: SessionDep, current_user: CurrentUser, task_id: UUID
) -> ProcessingTask:
    task = get_owned_task(session, task_id, current_user.id)
    if task is None:
        raise HTTPException(status_code=404, detail="Processing task not found.")
    return task
