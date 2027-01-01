"""Validated requests, model decisions and internal Phase 5 result contracts."""

from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.note_schemas import Anchor, AnchorPosition


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Scope(str, Enum):
    ALL = "all"
    PUBLIC = "public"
    PRIVATE = "private"
    CUSTOM = "custom"


Mode = Literal["search", "locate"]
Status = Literal[
    "ok", "insufficient_evidence", "invalid_model_output", "timed_out", "failed"
]
ToolName = Literal[
    "hybrid_search",
    "locate_exact_text",
    "list_documents",
    "semantic_search",
    "keyword_search",
    "read_document_section",
    "get_document_location",
]
Query = Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")]
Revision = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
SegmentId = Annotated[str, Field(min_length=1, max_length=120)]


class AgentInput(StrictModel):
    query: Query
    scope: Scope = Scope.ALL
    match_mode: Literal["adaptive", "literal"] = "adaptive"
    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=20)

    @model_validator(mode="after")
    def check_custom_scope(self) -> "AgentInput":
        if (self.scope == Scope.CUSTOM) != bool(self.document_ids):
            raise ValueError("Specify document_ids exactly when scope is custom.")
        return self


class AgentRequest(AgentInput):
    mode: Mode

    @model_validator(mode="after")
    def check_literal_mode(self) -> "AgentRequest":
        if self.match_mode == "literal" and self.mode != "locate":
            raise ValueError("Literal matching is available in Locate.")
        return self


class ListDocuments(StrictModel):
    tool: Literal["list_documents"]
    offset: int = Field(default=0, strict=True, ge=0, le=250)
    limit: int = Field(default=10, strict=True, ge=1, le=20)


class SearchTool(StrictModel):
    query: Query
    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=20)
    top_k: int = Field(default=5, strict=True, ge=1, le=5)


class HybridSearch(SearchTool):
    tool: Literal["hybrid_search"] = "hybrid_search"
    keywords: list[Annotated[str, Field(min_length=1, max_length=80)]] | None = Field(
        default=None, max_length=8
    )


class ExactText(SearchTool):
    tool: Literal["locate_exact_text"]


class SemanticSearch(SearchTool):
    tool: Literal["semantic_search"]


class KeywordSearch(SearchTool):
    tool: Literal["keyword_search"]


class ReadSection(StrictModel):
    tool: Literal["read_document_section"]
    document_id: UUID
    segment_id: SegmentId
    text_revision: Revision


class GetLocation(StrictModel):
    tool: Literal["get_document_location"]
    evidence_id: UUID | None = None
    chunk_id: UUID | None = None

    @model_validator(mode="after")
    def check_reference(self) -> "GetLocation":
        if (self.evidence_id is None) == (self.chunk_id is None):
            raise ValueError("Specify one evidence_id or chunk_id from this run.")
        return self


ToolCall = Annotated[
    ListDocuments | SemanticSearch | KeywordSearch | ReadSection | GetLocation,
    Field(discriminator="tool"),
]


class Plan(StrictModel):
    action: Literal["tools", "finish"]
    calls: list[ToolCall] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def check_action(self) -> "Plan":
        if (self.action == "tools") != bool(self.calls):
            raise ValueError("Only a tools action can contain tool calls.")
        return self


class QuotedClaim(StrictModel):
    evidence_id: UUID
    quote: Annotated[str, Field(min_length=1, max_length=600)]


class AnswerDraft(StrictModel):
    claims: list[QuotedClaim] = Field(default_factory=list, max_length=8)


class AnalysisDraft(StrictModel):
    text: Annotated[str, Field(min_length=1, max_length=500)]
    kind: Literal["analysis", "inference"]
    references: list[QuotedClaim] = Field(min_length=1, max_length=4)


class SynthesisDraft(StrictModel):
    claims: list[AnalysisDraft] = Field(default_factory=list, max_length=6)


class Decision(SynthesisDraft):
    action: Literal["answer", "refuse", "supplement"]
    gap: str | None = Field(default=None, max_length=300)
    calls: list[HybridSearch | ListDocuments | ReadSection | ExactText] = Field(
        default_factory=list, max_length=4
    )

    @model_validator(mode="after")
    def valid_action(self):
        if (self.action == "answer") != bool(self.claims) or (
            self.action == "supplement"
        ) != bool(self.calls):
            raise ValueError("One action, either claims or tools")
        if self.calls and not self.gap:
            raise ValueError("Missing information must be specified")
        return self


class SupportReview(StrictModel):
    approved: list[Annotated[int, Field(strict=True, ge=1, le=6)]] = Field(max_length=6)


class SearchClaim(StrictModel):
    text: str
    kind: Literal["analysis", "inference", "excerpt"]
    evidence_ids: list[UUID]


class DocumentLocation(StrictModel):
    document_id: UUID
    filename: str
    logical_path: str
    visibility: Literal["private", "public"] = "private"
    anchor: Anchor | None = None
    page_number: int | None = None
    segment_id: str | None = None
    text_revision: str | None = None
    source_locator: AnchorPosition | None = None
    location_precision: Literal["exact", "document"] = "document"


class Citation(StrictModel):
    evidence_id: UUID
    chunk_id: UUID | None = None
    excerpt: str
    retrieval_method: Literal["semantic", "keyword", "section"]
    relevance_score: float | None = None
    location: DocumentLocation


class LocatedDocument(StrictModel):
    location: DocumentLocation
    matches: list[Citation]


class Coverage(StrictModel):
    eligible_documents: int
    scoped_documents: int
    matched_documents: int
    methods: list[str] = Field(default_factory=list)
    exhaustive: bool = False
    match_mode: Literal["adaptive", "literal"] = "adaptive"
    scanned_documents: int = 0
    limits: list[str] = Field(default_factory=list)


class ResultBase(StrictModel):
    run_id: UUID
    status: Status
    tool_call_count: int
    duration_ms: int
    truncated: bool
    error_code: str | None = None


class SearchResult(ResultBase):
    claims: list[SearchClaim] = Field(default_factory=list)
    coverage: Coverage | None = None
    answer: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    related_documents: list[DocumentLocation] = Field(default_factory=list)


class LocateResult(ResultBase):
    documents: list[LocatedDocument] = Field(default_factory=list)
    matched_count: int = 0
    coverage: Coverage
