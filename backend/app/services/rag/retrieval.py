"""Scope-authorized exact cosine search over PostgreSQL real[] vectors."""

from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, cast, func, or_, select, true
from sqlalchemy.dialects.postgresql import ARRAY, REAL
from sqlmodel import Session, col

from app.core.config import settings
from app.models import Document, DocumentChunk, DocumentText, ProcessingStatus
from app.services.document_access import (
    DocumentScope,
    document_read_filter,
    readable_document_ids,
)
from app.services.rag.embedding import EmbeddingService
from app.services.rag.schemas import Source


class DocumentScopeError(ValueError):
    pass


def validate_document_scope(
    session: Session, actor_id: UUID, scope: DocumentScope, document_ids: set[UUID]
) -> None:
    if (
        not document_ids
        or readable_document_ids(session, actor_id, scope, document_ids) != document_ids
    ):
        raise DocumentScopeError("One or more documents were not found.")


class RetrievalService:
    def __init__(self, embedding: EmbeddingService) -> None:
        self.embedding = embedding

    def search(
        self,
        session: Session,
        actor_id: UUID,
        question: str,
        document_ids: list[UUID] | None,
        top_k: int,
        *,
        scope: DocumentScope = DocumentScope.PRIVATE,
    ) -> list[Source]:
        return [
            source
            for _, source in self.search_chunks(
                session,
                actor_id,
                question,
                document_ids,
                top_k,
                scope=scope,
            )
        ]

    def search_chunks(
        self,
        session: Session,
        actor_id: UUID,
        question: str,
        document_ids: list[UUID] | None,
        top_k: int,
        *,
        scope: DocumentScope,
        query_vector: list[float] | None = None,
    ) -> list[tuple[UUID, Source]]:
        """Return database chunk IDs and support query embedding outside a transaction."""
        if document_ids is not None:
            validate_document_scope(session, actor_id, scope, set(document_ids))

        chunk_id_col: ColumnElement[UUID] = col(DocumentChunk.id).label("chunk_id")
        candidates: Select[
            tuple[
                UUID, UUID, str, int, str, int, int, str | None, str | None, list[float]
            ]
        ] = (
            select(
                chunk_id_col,
                col(DocumentChunk.document_id),
                col(Document.filename),
                col(DocumentChunk.chunk_index),
                col(DocumentChunk.content),
                col(DocumentChunk.start_offset),
                col(DocumentChunk.end_offset),
                col(DocumentChunk.text_revision),
                col(DocumentChunk.segment_id),
                col(DocumentChunk.embedding),
            )
            .select_from(DocumentChunk)
            .join(
                Document,
                and_(
                    col(Document.id) == col(DocumentChunk.document_id),
                    col(Document.owner_id) == col(DocumentChunk.owner_id),
                ),
            )
            .outerjoin(DocumentText, col(DocumentText.document_id) == col(Document.id))
            .where(
                document_read_filter(actor_id, scope),
                col(Document.status) == ProcessingStatus.SUCCEEDED,
                col(Document.rag_index_status) == "ready",
                col(DocumentChunk.embedding_model) == self.embedding.model_key,
                or_(
                    col(DocumentChunk.text_revision).is_(None),
                    col(DocumentChunk.text_revision) == col(DocumentText.text_revision),
                ),
            )
        )
        if document_ids is not None:
            candidates = candidates.where(col(Document.id).in_(document_ids))
        if query_vector is None:
            precheck = candidates.with_only_columns(col(DocumentChunk.id)).limit(1)
            if session.connection().execute(precheck).first() is None:
                return []
            query_vector = self.embedding.embed_query(question)
        # Materialize only authorized chunks before expanding their vectors for scoring.
        authorized = (
            candidates.where(
                func.cardinality(col(DocumentChunk.embedding)) == len(query_vector),
                func.btrim(col(DocumentChunk.content)) != "",
            )
            .cte("authorized_chunks")
            .prefix_with("MATERIALIZED", dialect="postgresql")
        )
        pairs = (
            func.unnest(authorized.c.embedding, cast(query_vector, ARRAY(REAL())))
            .table_valued("component", "target")
            .render_derived()
        )
        score = select(
            func.sum(pairs.c.component * pairs.c.target).label("value")
        ).lateral("score")
        similarity = func.greatest(-1.0, func.least(1.0, score.c.value)).label(
            "retrieval_score"
        )
        statement = (
            select(
                authorized.c.chunk_id,
                authorized.c.document_id,
                authorized.c.filename,
                authorized.c.chunk_index,
                authorized.c.content.label("excerpt"),
                authorized.c.start_offset,
                authorized.c.end_offset,
                authorized.c.text_revision,
                authorized.c.segment_id,
                similarity,
            )
            .select_from(authorized.join(score, true()))
            .where(score.c.value >= settings.RAG_MIN_SCORE)
            .order_by(
                similarity.desc(), authorized.c.document_id, authorized.c.chunk_index
            )
            .limit(top_k)
        )
        rows = session.connection().execute(statement).mappings()
        return [(row["chunk_id"], Source.model_validate(row)) for row in rows]
