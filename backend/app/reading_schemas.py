from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.document_schemas import DocumentPublic


class ReadingSegment(BaseModel):
    id: str
    kind: Literal["page", "paragraph", "heading", "table_row", "markdown"]
    start: int
    end: int
    text: str
    page: int | None = None
    paragraph: int | None = None
    level: int | None = None
    table: int | None = None
    row: int | None = None
    cells: list[str] | None = None
    source_line: int | None = None
    source_end_line: int | None = None


class ReadingContent(BaseModel):
    document_id: UUID
    text_revision: str | None = None
    status: Literal["ready", "empty", "failed", "pending", "unavailable"]
    truncated: bool = False
    page_count: int | None = None
    segments: list[ReadingSegment] = Field(default_factory=list)
    next_offset: int | None = None


class ReadingPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    page: int | None = Field(default=None, ge=1)
    segment_id: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def one_position(self) -> "ReadingPosition":
        if (self.page is None) == (self.segment_id is None):
            raise ValueError("Supply a page or a segment, not both.")
        return self


class ReadingState(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    document_id: UUID
    is_pinned: bool
    pinned_at: datetime | None
    last_opened_at: datetime | None
    last_position: ReadingPosition | None


class WorkspaceDocument(BaseModel):
    document: DocumentPublic
    state: ReadingState


class WorkspaceDocuments(BaseModel):
    pinned: list[WorkspaceDocument]
    recent: list[WorkspaceDocument]
