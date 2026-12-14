"""Manually index a historical document without submitting a summary task."""

import argparse
from uuid import UUID

from sqlmodel import Session

from app.core.config import settings
from app.core.db import engine
from app.models import ProcessingStatus
from app.services.document_access import require_document_maintenance
from app.services.documents import DocumentError, storage_path
from app.services.rag.embedding import EmbeddingError
from app.services.rag.indexing import IndexUpdate, apply_index_update, prepare_index
from app.services.reading import save_snapshot
from app.services.reading_text import extract_reading_text


def reindex_document(document_id: UUID, owner_id: UUID) -> int:
    with Session(engine) as session:
        try:
            document = require_document_maintenance(session, document_id, owner_id)
        except DocumentError as exc:
            if exc.status_code == 404:
                raise DocumentError(
                    "No processed document found for this actor.", 404
                ) from exc
            raise
        if settings.RAG_EMBEDDING_BACKEND == "disabled":
            raise EmbeddingError("Embedding is not configured.")
        if document.status != ProcessingStatus.SUCCEEDED:
            raise DocumentError("No processed document found for this actor.")
        key, content_type, version, generation = (
            document.storage_key,
            document.content_type,
            document.updated_at,
            document.index_generation,
        )

    snapshot = None
    try:
        snapshot = extract_reading_text(storage_path(key), content_type)
        update = prepare_index(snapshot)
    except DocumentError as exc:
        update = IndexUpdate(error=str(exc))

    with Session(engine) as session:
        document = require_document_maintenance(
            session, document_id, owner_id, lock=True
        )
        if (
            document.status != ProcessingStatus.SUCCEEDED
            or document.updated_at != version
            or document.index_generation != generation
        ):
            raise DocumentError("Document changed while indexing; run reindex again.")
        if snapshot is not None and update.error is None:
            save_snapshot(session, document, snapshot)
            session.flush()
        apply_index_update(session, document, update)
        error = document.rag_index_error
        session.commit()
    if error is not None:
        raise EmbeddingError(error)
    return len(update.vectors)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document_id", type=UUID)
    parser.add_argument(
        "--actor-id",
        "--owner-id",
        dest="actor_id",
        type=UUID,
        required=True,
        help="User performing the reindex operation (a public document requires an administrator).",
    )
    args = parser.parse_args()
    try:
        count = reindex_document(args.document_id, args.actor_id)
    except (DocumentError, EmbeddingError) as exc:
        parser.exit(1, f"{exc}\n")
    parser.exit(0, f"Indexed {count} chunks.\n")


if __name__ == "__main__":
    main()
