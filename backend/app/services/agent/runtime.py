"""Phase 4 internal entry point. Callers provide the authenticated actor and planner."""

from dataclasses import dataclass
from time import monotonic
from typing import cast
from uuid import UUID, uuid4

from anyio import fail_after
from langsmith.run_helpers import tracing_context
from pydantic import ValidationError

from app.services.agent.graph import RunContext, bounded_io, build_graph
from app.services.agent.literal import scan_literal
from app.services.agent.planner import AgentModel, ModelError, ModelOutputError
from app.services.agent.schemas import (
    AgentRequest,
    Citation,
    Coverage,
    LocatedDocument,
    LocateResult,
    ResultBase,
    SearchResult,
    Status,
)
from app.services.agent.state import AgentBudget, AgentState, initial_state
from app.services.agent.tools import AuthorizedScope, DocumentTools, ScopeDenied
from app.services.agent.trace import RunTrace, TraceEvent
from app.services.release_policy import PolicyDenied


@dataclass(frozen=True)
class AgentExecution:
    result: SearchResult | LocateResult
    trace: tuple[TraceEvent, ...]
    source_ids: frozenset[UUID] = frozenset()
    versions: tuple[tuple[UUID, str | None], ...] = ()


class MeasuredModel:
    def __init__(self, model, trace, adaptive):
        self.model = model
        self.trace = trace
        self.transport = getattr(model, "model", model)
        if hasattr(self.transport, "client"):
            self.transport.isolate = adaptive
        self.context = None

    async def complete(self, purpose, data, *, timeout):
        ctx = self.context
        with self.trace.span(
            "llm_" + purpose,
            ctx.round_number,
            ctx.attempts,
            len(data.get("evidence", [])),
        ) as span:
            try:
                return await self.model.complete(purpose, data, timeout=timeout)
            finally:
                usage = getattr(self.transport, "last_usage", None)
                span.details = {
                    key: getattr(usage, key, None)
                    for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                }


class DocumentAgent:
    def __init__(
        self,
        tools: DocumentTools,
        model: AgentModel,
        *,
        budget: AgentBudget = AgentBudget(),
        synthesis: bool = False,
        adaptive: bool = False,
    ) -> None:
        self.tools = tools
        self.model = model
        self.budget = budget
        self.synthesis = synthesis
        self.adaptive = adaptive
        self.graph = build_graph(adaptive=adaptive)

    async def run(
        self, actor_id: UUID, request: AgentRequest, *, run_id: UUID | None = None
    ) -> AgentExecution:
        start = monotonic()
        run_id = run_id or uuid4()
        trace = RunTrace(run_id, request.mode)
        state = initial_state(run_id, request.mode, request.query)
        scope: AuthorizedScope | None = None
        context: RunContext | None = None
        status: Status
        error: str | None
        try:
            with fail_after(self.budget.total_seconds):
                with trace.span("authorize", 0, 0, 0):
                    scope = await bounded_io(
                        lambda: self.tools.authorize(
                            actor_id, request, self.budget.max_documents
                        ),
                        min(self.budget.tool_seconds, self.budget.total_seconds),
                    )
                if scope.eligible_count > len(scope.ids):
                    state["limits"].add("scope_document_limit")
                if self.adaptive and await bounded_io(
                    lambda: self.tools.index_incomplete(scope), self.budget.tool_seconds
                ):
                    state["limits"].add("index_truncated")
                meter = MeasuredModel(self.model, trace, self.adaptive)
                context = RunContext(
                    scope,
                    self.tools,
                    meter,
                    self.budget,
                    trace,
                    start + self.budget.total_seconds,
                    synthesis=self.synthesis,
                    adaptive=self.adaptive,
                )
                meter.context = context
                if request.match_mode == "literal":
                    context.attempts = 1
                    with trace.span(
                        "literal_scan", 1, 1, 0, tool="keyword_search"
                    ) as span:
                        scan = await bounded_io(
                            lambda: scan_literal(
                                self.tools,
                                scope,
                                request.query,
                                self.budget,
                                context.deadline,
                            ),
                            context.seconds(self.budget.tool_seconds),
                        )
                        state["evidence"] = scan.evidence
                        state["scanned_documents"] = scan.scanned
                        state["limits"].update(scan.limits)
                        state["methods"].add("keyword_search")
                        span.evidence_count = len(scan.evidence)
                    with trace.span(
                        "output_validation", 1, 1, len(scan.evidence)
                    ) as span:
                        if not await context.still_valid(state):
                            span.error = "source_changed"
                            state["limits"].add("source_changed")
                            state["error_code"] = "source_changed"
                        elif scan.evidence:
                            state["status"] = "ok"
                            state["citations"] = [
                                item["citation"] for item in scan.evidence
                            ]
                        else:
                            state["error_code"] = "no_evidence"
                elif scope.ids:
                    # This graph uses only the payload-free local RunTrace.
                    with tracing_context(enabled=False, parent=False):
                        state = cast(
                            AgentState,
                            await self.graph.ainvoke(
                                state,
                                context=context,
                                config={"recursion_limit": 20, "callbacks": []},
                            ),
                        )
                status = state["status"] or "insufficient_evidence"
                error = state["error_code"] or (
                    "no_documents" if not scope.ids else None
                )
        except (ScopeDenied, PolicyDenied):
            # The API adapter can map actor-supplied invalid custom scope to a 404.
            raise
        except TimeoutError:
            status, error = "timed_out", "deadline"
            state["limits"].add("time_budget")
        except (ValidationError, ModelOutputError):
            status, error = "invalid_model_output", "model_schema"
        except ModelError:
            status, error = "failed", "model_unavailable"
        except Exception:
            status, error = "failed", "execution_error"

        result_base = ResultBase(
            run_id=run_id,
            status=status,
            tool_call_count=context.attempts if context else 0,
            duration_ms=int((monotonic() - start) * 1000),
            truncated=bool(state["limits"]),
            error_code=error,
        )
        citations = state["citations"] if status == "ok" else []
        by_document: dict[UUID, list[Citation]] = {}
        for citation in citations:
            by_document.setdefault(citation.location.document_id, []).append(citation)
        coverage = Coverage(
            eligible_documents=scope.eligible_count if scope else 0,
            scoped_documents=len(scope.ids) if scope else 0,
            matched_documents=len(by_document),
            methods=sorted(state["methods"]),
            limits=sorted(state["limits"]),
            match_mode=request.match_mode,
            scanned_documents=state["scanned_documents"],
            exhaustive=(
                scope is not None
                and status in {"ok", "insufficient_evidence"}
                and request.match_mode == "literal"
                and state["scanned_documents"] == len(scope.ids)
                and not state["limits"]
            ),
        )
        result: SearchResult | LocateResult
        if request.mode == "search":
            result = SearchResult(
                **result_base.model_dump(mode="python"),
                answer=state["answer"] if status == "ok" else None,
                citations=citations,
                claims=state["claims"] if status == "ok" else [],
                coverage=coverage,
                related_documents=[items[0].location for items in by_document.values()],
            )
        else:
            if request.match_mode == "adaptive":
                by_document = dict(
                    sorted(
                        by_document.items(),
                        key=lambda pair: (
                            not any(
                                item.retrieval_method == "keyword" for item in pair[1]
                            ),
                            -max((item.relevance_score or 0) for item in pair[1]),
                            pair[1][0].location.filename.casefold(),
                            pair[0],
                        ),
                    )
                )
            documents = [
                LocatedDocument(location=items[0].location, matches=items)
                for items in by_document.values()
            ]
            result = LocateResult(
                **result_base.model_dump(mode="python"),
                documents=documents,
                matched_count=len(documents),
                coverage=coverage,
            )
        versions = {
            item["citation"].location.document_id: item["revision"]
            for item in state["evidence"]
        }
        with trace.span(
            "result",
            state["retrieval_round"],
            result.tool_call_count,
            len(state["evidence"]),
        ) as span:
            span.error = error
            span.details = {
                "status": status,
                "path": context.path if context else "none",
                "evidence_chars": sum(
                    len(x["citation"].excerpt) for x in state["evidence"]
                ),
                "new_after_first": len(state["evidence"]) - context.first_count
                if context and context.path == "slow"
                else 0,
            }
        return AgentExecution(
            result=result,
            trace=tuple(trace.events),
            source_ids=frozenset(state["documents_seen"] | versions.keys()),
            versions=tuple(versions.items()),
        )
