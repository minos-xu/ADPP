"""Build a bounded batch of missing historical reading snapshots without model calls."""

import argparse
import sys
from uuid import UUID

from sqlmodel import Session, col, select

from app.core.db import engine
from app.models import Document, DocumentText, ProcessingStatus
from app.services.documents import storage_path
from app.services.reading import save_snapshot
from app.services.reading_text import extract_reading_text


def backfill_reading(limit: int, document_id: UUID | None = None) -> int:
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100.")
    eligible = col(Document.status).in_(
        [ProcessingStatus.SUCCEEDED.value, ProcessingStatus.FAILED.value]
    )
    statement = (
        select(Document.id, Document.storage_key, Document.content_type)
        .outerjoin(DocumentText, col(Document.id) == col(DocumentText.document_id))
        .where(eligible, col(DocumentText.document_id).is_(None))
        .order_by(col(Document.created_at), col(Document.id))
        .limit(limit)
    )
    if document_id is not None:
        statement = statement.where(Document.id == document_id)
    with Session(engine) as session:
        documents = session.exec(statement).all()

    written = 0
    for doc_id, key, content_type in documents:
        snapshot = extract_reading_text(storage_path(key), content_type)
        with Session(engine) as session:
            document = session.exec(
                select(Document)
                .where(Document.id == doc_id, eligible)
                .with_for_update()
            ).first()
            existing = session.get(DocumentText, doc_id)
            if document is None or document.storage_key != key or existing is not None:
                continue
            save_snapshot(session, document, snapshot)
            session.commit()
            written += 1
    return written


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--document-id", type=UUID)
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100")
    sys.stdout.write(
        f"Reading snapshots written: {backfill_reading(args.limit, args.document_id)}\n"
    )
