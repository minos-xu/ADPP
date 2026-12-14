from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


def _require_text(value: str) -> str:
    if not value.strip() or "\x00" in value:
        raise ValueError("Supply non-blank text without null characters.")
    return value


NoteContent = Annotated[
    str, Field(min_length=1, max_length=8000), AfterValidator(_require_text)
]
Quote = Annotated[
    str, Field(min_length=1, max_length=2000), AfterValidator(_require_text)
]


class AnchorDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    segment_id: str = Field(min_length=1, max_length=80)
    start: int | None = Field(default=None, ge=0, strict=True)
    end: int | None = Field(default=None, ge=1, strict=True)
    quote: Quote
    page_only: bool = False
    prefix: str | None = Field(default=None, max_length=64)
    suffix: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def validate_interval(self) -> "AnchorDraft":
        if self.page_only and (self.start is not None or self.end is not None):
            raise ValueError("Page-only locations cannot contain offsets.")
        if (self.start is None) != (self.end is None):
            raise ValueError("Supply both offsets or neither.")
        if self.start is not None and self.end is not None:
            if self.end - self.start not in range(1, 2001):
                raise ValueError("The selection must span 1 to 2000 characters.")
        return self


class AnchorPosition(BaseModel):
    kind: Literal["page", "paragraph", "heading", "table_row", "markdown"]
    page: int | None = None
    paragraph: int | None = None
    table: int | None = None
    row: int | None = None
    column: int | None = None
    end_column: int | None = None
    source_line: int | None = None
    source_end_line: int | None = None


class Anchor(AnchorDraft):
    document_id: UUID
    position: AnchorPosition | None = None
    resolution: Literal["exact", "segment_only", "document_only", "ambiguous", "stale"]


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: AnchorDraft
    note_content: NoteContent


class NoteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_updated_at: AwareDatetime
    anchor: AnchorDraft | None = None
    note_content: NoteContent | None = None

    @model_validator(mode="after")
    def require_change(self) -> "NoteUpdate":
        changes = self.model_fields_set - {"expected_updated_at"}
        if not changes or any(getattr(self, field) is None for field in changes):
            raise ValueError("Supply new note content or an anchor.")
        return self


class NotePublic(BaseModel):
    id: UUID
    document_id: UUID
    selected_text: str
    note_content: str
    anchor: Anchor
    created_at: datetime
    updated_at: datetime


class NotesPublic(BaseModel):
    data: list[NotePublic]
    count: int
