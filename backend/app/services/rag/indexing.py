"""Prepare vectors outside the database transaction, then replace atomically."""

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice

from sqlmodel import Session, col, delete

from app.core.config import settings
from app.models import Document, DocumentChunk, DocumentText
from app.services.rag.chunking import TextChunk, split_text
from app.services.rag.embedding import EmbeddingError, EmbeddingService
from app.services.reading_text import TextSnapshot


@dataclass(frozen=True)
class LocatedChunk:
    segment_id: str
    chunk: TextChunk


@dataclass(frozen=True)
class IndexUpdate:
    vectors: tuple[tuple[LocatedChunk, list[float]], ...] = ()
    model: str = ""
    error: str | None = None
    truncated: bool = False
    text_revision: str | None = None


def snapshot_chunks(
    snapshot: TextSnapshot, limit: int, size: int, overlap: int
) -> Iterator[LocatedChunk]:
    for segment in snapshot.segments:
        start = int(segment["start"])
        if start >= limit:
            break
        end = min(int(segment["end"]), limit)
        for chunk in split_text(snapshot.text[start:end], size, overlap):
            yield LocatedChunk(
                str(segment["id"]),
                TextChunk(chunk.content, start + chunk.start, start + chunk.end),
            )


def prepare_index(snapshot: TextSnapshot) -> IndexUpdate:
    limit = settings.RAG_MAX_INDEX_CHARS
    count = settings.RAG_MAX_INDEX_CHUNKS
    chunks = list(
        islice(
            snapshot_chunks(
                snapshot, limit, settings.RAG_CHUNK_SIZE, settings.RAG_CHUNK_OVERLAP
            ),
            count + 1,
        )
    )
    truncated = snapshot.truncated or len(snapshot.text) > limit or len(chunks) > count
    chunks = chunks[:count]
    if not chunks:
        return IndexUpdate(error="No text chunks to index.")
    service = EmbeddingService()
    try:
        vectors = service.embed_texts([entry.chunk.content for entry in chunks])
    except EmbeddingError as exc:
        return IndexUpdate(error=str(exc))
    return IndexUpdate(
        tuple(zip(chunks, vectors, strict=True)),
        service.model_key,
        truncated=truncated,
        text_revision=snapshot.revision,
    )


def apply_index_update(
    session: Session, document: Document, update: IndexUpdate
) -> None:
    """Caller holds the document row lock and owns the transaction."""
    document.index_generation += 1
    if update.error is not None:
        document.rag_index_status = "failed"
        document.rag_index_error = update.error
        return
    snapshot = session.get(DocumentText, document.id)
    if snapshot is None or snapshot.text_revision != update.text_revision:
        document.rag_index_status = "failed"
        document.rag_index_error = "Reading snapshot changed while indexing."
        return
    session.connection().execute(
        delete(DocumentChunk).where(col(DocumentChunk.document_id) == document.id)
    )
    session.add_all(
        DocumentChunk(
            document_id=document.id,
            owner_id=document.owner_id,
            chunk_index=index,
            content=entry.chunk.content,
            start_offset=entry.chunk.start,
            end_offset=entry.chunk.end,
            text_revision=update.text_revision,
            segment_id=entry.segment_id,
            embedding_model=update.model,
            embedding=vector,
        )
        for index, (entry, vector) in enumerate(update.vectors)
    )
    document.rag_index_status = "ready"
    document.rag_index_error = None
    document.rag_index_truncated = update.truncated
