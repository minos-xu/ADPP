import uuid
from datetime import datetime, timezone
from enum import Enum

from pydantic import EmailStr
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL, TSVECTOR
from sqlmodel import Field, Relationship, SQLModel


def get_datetime_utc() -> datetime:
    return datetime.now(timezone.utc)


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    is_superuser: bool = False
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on creation
class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)


class UserRegister(SQLModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on update, all are optional
class UserUpdate(UserBase):
    email: EmailStr | None = Field(default=None, max_length=255)  # type: ignore[assignment]
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UserUpdateMe(SQLModel):
    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)


class UpdatePassword(SQLModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    items: list["Item"] = Relationship(back_populates="owner", cascade_delete=True)


# Properties to return via API, id is always required
class UserPublic(UserBase):
    id: uuid.UUID
    created_at: datetime | None = None


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


# Shared properties
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Properties to receive on item creation
class ItemCreate(ItemBase):
    pass


# Properties to receive on item update
class ItemUpdate(ItemBase):
    title: str | None = Field(default=None, min_length=1, max_length=255)  # type: ignore[assignment]


# Database model, database table inferred from class name
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: str | None = None


class NewPassword(SQLModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class ProcessingStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DocumentVisibility(str, Enum):
    PRIVATE = "private"
    PUBLIC = "public"


class Document(SQLModel, table=True):
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="ck_document_status",
        ),
        CheckConstraint("file_size > 0", name="ck_document_file_size"),
        CheckConstraint("index_generation >= 0", name="ck_document_index_generation"),
        CheckConstraint(
            "visibility IN ('private', 'public')", name="ck_document_visibility"
        ),
        UniqueConstraint("storage_key", name="uq_document_storage_key"),
        UniqueConstraint("id", "owner_id", name="uq_document_id_owner"),
        CheckConstraint(
            "rag_index_status IN ('not_indexed', 'ready', 'failed')",
            name="ck_document_rag_index_status",
        ),
        Index("ix_document_owner_created", "owner_id", "created_at"),
        Index("ix_document_visibility_created_id", "visibility", "created_at", "id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="RESTRICT"
    )
    visibility: str = Field(
        default=DocumentVisibility.PRIVATE.value,
        max_length=7,
        sa_column_kwargs={"server_default": DocumentVisibility.PRIVATE.value},
    )
    filename: str = Field(max_length=255)
    storage_key: str = Field(max_length=64)
    content_type: str = Field(max_length=127)
    file_size: int
    status: str = Field(default=ProcessingStatus.PENDING.value, max_length=16)
    rag_index_status: str = Field(default="not_indexed", max_length=16)
    rag_index_error: str | None = Field(default=None, sa_type=Text)
    rag_index_truncated: bool = False
    index_generation: int = Field(
        default=0, sa_type=BigInteger, sa_column_kwargs={"server_default": "0"}
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class DocumentText(SQLModel, table=True):
    __tablename__ = "document_text"
    __table_args__ = (
        CheckConstraint(
            "text_status IN ('ready', 'empty', 'failed')",
            name="ck_document_text_status",
        ),
    )

    document_id: uuid.UUID = Field(
        foreign_key="document.id", primary_key=True, ondelete="CASCADE"
    )
    text_revision: str = Field(max_length=64)
    canonical_text: str = Field(sa_type=Text)
    segments_json: list[dict[str, str | int]] = Field(
        sa_column=Column(JSONB, nullable=False)
    )
    text_status: str = Field(max_length=8)
    truncated: bool = False
    page_count: int | None = None
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class DocumentNote(SQLModel, table=True):
    __tablename__ = "document_note"
    __table_args__ = (
        CheckConstraint(
            "char_length(selected_text) BETWEEN 1 AND 2000",
            name="ck_document_note_selected_text",
        ),
        CheckConstraint(
            "char_length(note_content) BETWEEN 1 AND 8000",
            name="ck_document_note_content",
        ),
        CheckConstraint(
            "jsonb_typeof(anchor_json) = 'object'", name="ck_document_note_anchor"
        ),
        Index(
            "ix_document_note_owner_document_created",
            "owner_id",
            "document_id",
            "created_at",
            "id",
        ),
        Index("ix_document_note_document", "document_id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", ondelete="CASCADE")
    document_id: uuid.UUID = Field(foreign_key="document.id", ondelete="CASCADE")
    selected_text: str = Field(sa_type=Text)
    note_content: str = Field(sa_type=Text)
    anchor_json: dict[str, object] = Field(sa_column=Column(JSONB, nullable=False))
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class UserDocument(SQLModel, table=True):
    __tablename__ = "user_document"
    __table_args__ = (
        CheckConstraint(
            "is_pinned = (pinned_at IS NOT NULL)", name="ck_user_document_pin"
        ),
        Index("ix_user_document_document", "document_id"),
        Index("ix_user_document_recent", "user_id", "last_opened_at"),
        Index("ix_user_document_pinned", "user_id", "pinned_at"),
    )

    user_id: uuid.UUID = Field(
        foreign_key="user.id", primary_key=True, ondelete="CASCADE"
    )
    document_id: uuid.UUID = Field(
        foreign_key="document.id", primary_key=True, ondelete="CASCADE"
    )
    is_pinned: bool = False
    pinned_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    last_opened_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    last_position: dict[str, object] | None = Field(
        default=None, sa_column=Column(JSONB)
    )


class ProcessingTask(SQLModel, table=True):
    __tablename__ = "processing_task"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="ck_processing_task_status",
        ),
        CheckConstraint("retry_count >= 0", name="ck_processing_task_retry_count"),
        UniqueConstraint("celery_task_id", name="uq_processing_task_celery_id"),
        Index("ix_processing_task_document_created", "document_id", "created_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    document_id: uuid.UUID = Field(
        foreign_key="document.id", nullable=False, ondelete="CASCADE"
    )
    celery_task_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    status: str = Field(default=ProcessingStatus.PENDING.value, max_length=16)
    retry_count: int = 0
    error_message: str | None = Field(default=None, sa_type=Text)
    result_json: dict[str, object] | None = Field(default=None, sa_column=Column(JSONB))
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    started_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    completed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )


class DocumentChunk(SQLModel, table=True):
    __tablename__ = "document_chunk"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "owner_id"],
            ["document.id", "document.owner_id"],
            name="fk_chunk_document_owner",
            ondelete="CASCADE",
        ),
        UniqueConstraint("document_id", "chunk_index", name="uq_chunk_document_index"),
        CheckConstraint(
            "chunk_index >= 0 AND start_offset >= 0 AND end_offset > start_offset",
            name="ck_chunk_offsets",
        ),
        Index("ix_chunk_search_tsv", "search_tsv", postgresql_using="gin"),
        Index("ix_chunk_owner_model", "owner_id", "embedding_model"),
        CheckConstraint(
            "(text_revision IS NULL) = (segment_id IS NULL)",
            name="ck_chunk_location_pair",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    document_id: uuid.UUID
    owner_id: uuid.UUID
    chunk_index: int
    search_tsv: str | None = Field(
        default=None, sa_column=Column(TSVECTOR(), nullable=True)
    )
    content: str = Field(sa_type=Text)
    start_offset: int
    end_offset: int
    text_revision: str | None = Field(default=None, max_length=64)
    segment_id: str | None = Field(default=None, max_length=120)
    embedding_model: str = Field(max_length=215)
    embedding: list[float] = Field(sa_column=Column(ARRAY(REAL()), nullable=False))
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class AgentRun(SQLModel, table=True):
    __tablename__ = "agent_run"
    __table_args__ = (
        CheckConstraint("mode IN ('search', 'locate')", name="ck_agent_run_mode"),
        Index("ix_agent_run_owner_created_id", "owner_id", "created_at", "id"),
    )

    id: uuid.UUID = Field(primary_key=True)
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    mode: str = Field(max_length=6)
    query: str = Field(max_length=500)
    status: str = Field(max_length=32)
    scope_json: dict[str, object] = Field(sa_column=Column(JSONB, nullable=False))
    sources_json: dict[str, object] = Field(sa_column=Column(JSONB, nullable=False))
    result_json: dict[str, object] = Field(sa_column=Column(JSONB, nullable=False))
    trace_v1_json: list[dict[str, object]] | None = Field(
        default=None, sa_column=Column(JSONB, nullable=True)
    )
    trace_json: list[dict[str, object]] = Field(sa_column=Column(JSONB, nullable=False))
    duration_ms: int
    tool_call_count: int
    error_code: str | None = Field(default=None, max_length=40)
    created_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    completed_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )


@event.listens_for(DocumentChunk, "before_insert")
@event.listens_for(DocumentChunk, "before_update")
def _index_terms(mapper, connection, target):
    from app.services.rag.lexical import terms

    target.search_tsv = func.to_tsvector("simple", " ".join(terms(target.content)))
