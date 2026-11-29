import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints

from app.models import ProcessingStatus


class DocumentPublic(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    file_size: int
    status: ProcessingStatus
    created_at: datetime
    updated_at: datetime


class DocumentsPublic(BaseModel):
    data: list[DocumentPublic]
    count: int


class TaskSubmitted(BaseModel):
    document_id: uuid.UUID
    task_id: uuid.UUID
    status: ProcessingStatus


class KeyInformation(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    document_type: str = Field(min_length=1, max_length=200)
    main_topic: str = Field(min_length=1, max_length=500)


TokenCount = Annotated[int, Field(strict=True, ge=0)]


class ModelUsage(BaseModel):
    prompt_tokens: TokenCount | None = None
    completion_tokens: TokenCount | None = None
    total_tokens: TokenCount | None = None
    prompt_cache_hit_tokens: TokenCount | None = None
    prompt_cache_miss_tokens: TokenCount | None = None


class ModelResponseMetadata(BaseModel):
    model: str | None = None
    finish_reason: str | None = None
    usage: ModelUsage | None = None


class DocumentSummary(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    summary: str = Field(min_length=1, max_length=4_000)
    key_points: list[
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
        ]
    ] = Field(min_length=1, max_length=20)
    key_information: KeyInformation
    _model_response: ModelResponseMetadata | None = PrivateAttr(default=None)

    @property
    def model_response(self) -> ModelResponseMetadata | None:
        return self._model_response


class ProcessingResult(DocumentSummary):
    input_characters: int
    input_truncated: bool
    llm: ModelResponseMetadata | None = None


class TaskPublic(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    status: ProcessingStatus
    retry_count: int
    error_message: str | None
    result_json: ProcessingResult | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class TasksPublic(BaseModel):
    data: list[TaskPublic]
    count: int
