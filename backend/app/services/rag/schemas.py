from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.services.document_access import DocumentScope


class QueryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=2000)
    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=20)
    top_k: int | None = Field(default=None, ge=1, le=12)
    scope: DocumentScope | None = None


class Source(BaseModel):
    document_id: UUID
    filename: str
    chunk_index: int
    excerpt: str
    start_offset: int
    end_offset: int
    retrieval_score: float
    text_revision: str | None = None
    segment_id: str | None = None


class AnswerDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    answer: str = Field(min_length=1, max_length=4000)
    citations: list[Annotated[int, Field(strict=True, ge=1)]] = Field(max_length=12)


class CitedSource(Source):
    citation: int


class QueryResult(BaseModel):
    answer: str
    sources: list[CitedSource]
