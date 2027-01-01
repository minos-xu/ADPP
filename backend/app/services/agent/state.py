"""Per-request graph data. Model clients, actor scope and Sessions live outside State."""

from dataclasses import dataclass
from typing import NotRequired, TypedDict
from uuid import UUID

from app.services.agent.schemas import Citation, Mode, Plan, SearchClaim, Status


class Evidence(TypedDict):
    window: NotRequired[tuple[int, int]]
    citation: Citation
    revision: str | None
    generation: int | None


class AgentState(TypedDict):
    run_id: UUID
    mode: Mode
    query: str
    retrieval_round: int
    tool_call_count: int
    plan: Plan | None
    evidence: list[Evidence]
    documents_seen: set[UUID]
    feedback: list[dict[str, object]]
    limits: set[str]
    methods: set[str]
    status: Status | None
    error_code: str | None
    answer: str | None
    citations: list[Citation]
    claims: list[SearchClaim]
    scanned_documents: int


def initial_state(run_id: UUID, mode: Mode, query: str) -> AgentState:
    return {
        "run_id": run_id,
        "mode": mode,
        "query": query,
        "retrieval_round": 0,
        "tool_call_count": 0,
        "plan": None,
        "evidence": [],
        "documents_seen": set(),
        "feedback": [],
        "limits": set(),
        "methods": set(),
        "status": None,
        "error_code": None,
        "answer": None,
        "citations": [],
        "claims": [],
        "scanned_documents": 0,
    }


@dataclass(frozen=True)
class AgentBudget:
    rounds: int = 2
    tool_calls: int = 6
    max_documents: int = 250
    max_evidence: int = 20
    max_evidence_chars: int = 8_000
    total_seconds: float = 60
    model_seconds: float = 15
    tool_seconds: float = 8

    def __post_init__(self) -> None:
        if not (
            1 <= self.rounds <= 4
            and 1 <= self.tool_calls <= 6
            and 1 <= self.max_documents <= 250
            and 1 <= self.max_evidence <= 20
            and 1 <= self.max_evidence_chars <= 8_000
            and 0 < self.total_seconds <= 60
            and 0 < self.model_seconds <= 15
            and 0 < self.tool_seconds <= 8
        ):
            raise ValueError("Agent budget exceeds the configured safety limits.")
