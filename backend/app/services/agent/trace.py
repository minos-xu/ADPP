"""Run-local event collector. Event fields accept no model or document payloads."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic
from uuid import UUID

from pydantic import Field

from app.services.agent.schemas import Mode, StrictModel, ToolName


class TraceEvent(StrictModel):
    run_id: UUID
    mode: Mode
    node_name: str
    tool_name: ToolName | None = None
    retrieval_round: int
    tool_call_count: int
    duration_ms: int
    status: str
    error_type: str | None = None
    details: dict = Field(default_factory=dict)
    evidence_count: int


@dataclass
class Span:
    evidence_count: int
    error: str | None = None
    details: dict | None = None


class RunTrace:
    def __init__(self, run_id: UUID, mode: Mode) -> None:
        self.run_id = run_id
        self.mode = mode
        self.events: list[TraceEvent] = []

    @contextmanager
    def span(
        self,
        node: str,
        round_number: int,
        tool_count: int,
        evidence_count: int,
        *,
        tool: ToolName | None = None,
    ) -> Iterator[Span]:
        start = monotonic()
        outcome = Span(evidence_count)
        try:
            yield outcome
        except BaseException as exc:
            outcome.error = outcome.error or (
                "timeout" if isinstance(exc, TimeoutError) else type(exc).__name__
            )
            raise
        finally:
            self.events.append(
                TraceEvent(
                    run_id=self.run_id,
                    mode=self.mode,
                    node_name=node,
                    tool_name=tool,
                    retrieval_round=round_number,
                    tool_call_count=tool_count,
                    duration_ms=int((monotonic() - start) * 1000),
                    status="ok" if outcome.error is None else "error",
                    error_type=outcome.error,
                    details=outcome.details or {},
                    evidence_count=outcome.evidence_count,
                )
            )
