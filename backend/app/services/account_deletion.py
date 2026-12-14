"""Delete a user and owned private documents using the processing lock order."""

from uuid import UUID

from sqlmodel import Session, col, delete, select

from app.models import (
    Document,
    DocumentVisibility,
    Item,
    ProcessingStatus,
    ProcessingTask,
    User,
)
from app.services.documents import DocumentError, discard_file


def delete_account(
    session: Session, user_id: UUID, *, self_delete: bool = False
) -> None:
    # Uploads take a lock on this same User row before inserting a document.
    user = session.exec(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if user is None:
        raise DocumentError("User not found", 404)
    if self_delete and not user.is_active:
        raise DocumentError("Inactive user", 400)

    documents = session.exec(
        select(Document)
        .where(Document.owner_id == user_id)
        .order_by(col(Document.id))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if any(doc.visibility == DocumentVisibility.PUBLIC for doc in documents):
        raise DocumentError("Cannot delete an account that owns public documents.", 409)
    if self_delete and user.is_superuser:
        raise DocumentError("Super users are not allowed to delete themselves", 403)

    running_task = session.exec(
        select(ProcessingTask.id)
        .join(Document, col(ProcessingTask.document_id) == col(Document.id))
        .where(
            Document.owner_id == user_id,
            ProcessingTask.status == ProcessingStatus.RUNNING,
        )
        .limit(1)
    ).first()
    if running_task is not None or any(
        doc.status == ProcessingStatus.RUNNING for doc in documents
    ):
        raise DocumentError(
            "Cannot delete an account while its documents are running.", 409
        )

    keys = [doc.storage_key for doc in documents]
    session.exec(delete(Document).where(col(Document.owner_id) == user_id))
    session.exec(delete(Item).where(col(Item.owner_id) == user_id))
    session.delete(user)
    session.commit()

    for key in keys:
        discard_file(key)
