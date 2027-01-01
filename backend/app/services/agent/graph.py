"""Single bounded StateGraph for search and locate."""

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal, TypeVar
from uuid import UUID

from anyio import fail_after, to_thread
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from pydantic import ValidationError

from app.core.config import settings
from app.services.agent.evidence import (
    bounded_feedback,
    merge_evidence,
    model_input,
    validate_claims,
)
from app.services.agent.planner import AgentModel, ModelOutputError
from app.services.agent.schemas import AnswerDraft, GetLocation, Plan, Status
from app.services.agent.state import AgentBudget, AgentState
from app.services.agent.synthesis import prepare_claims, review_input, reviewed_claims
from app.services.agent.tools import AuthorizedScope, DocumentTools, ToolRejected
from app.services.agent.trace import RunTrace

T = TypeVar("T")
IO_SLOTS = BoundedSemaphore(2)


async def bounded_io(call: Callable[[], T], seconds: float) -> T:
    def execute() -> T:
        if not IO_SLOTS.acquire(blocking=False):
            raise RuntimeError("Agent document workers are busy.")
        try:
            return call()
        finally:
            IO_SLOTS.release()

    with fail_after(seconds):
        # The worker keeps its slot and closes its Session even if the run is cancelled.
        return await to_thread.run_sync(execute, abandon_on_cancel=True)


@dataclass
class RunContext:
    scope: AuthorizedScope
    tools: DocumentTools
    model: AgentModel
    budget: AgentBudget
    trace: RunTrace
    deadline: float
    attempts: int = 0
    synthesis: bool = False
    adaptive: bool = False
    path: str = "plan_first"
    first_count: int = 0
    draft: str | None = None
    successful: set[str] = field(default_factory=set)
    corpus_version: str = ""
    no_gain: int = 0
    round_number: int = 0

    def seconds(self, maximum: float) -> float:
        remaining = min(maximum, self.deadline - monotonic())
        if remaining <= 0:
            raise TimeoutError
        return remaining

    async def still_valid(self, state: AgentState) -> bool:
        return await bounded_io(
            lambda: self.tools.still_valid(
                self.scope, state["evidence"], state["documents_seen"]
            ),
            self.seconds(self.budget.tool_seconds),
        )


def stopped(status: Status, code: str) -> dict[str, object]:
    return {"status": status, "error_code": code}


async def plan_node(
    state: AgentState, runtime: Runtime[RunContext]
) -> dict[str, object]:
    context = runtime.context
    round_number = state["retrieval_round"] + 1
    context.round_number = round_number
    with context.trace.span(
        "planner", round_number, context.attempts, len(state["evidence"])
    ) as span:
        if not await context.still_valid(state):
            span.error = "source_changed"
            return stopped("insufficient_evidence", "source_changed")
        seconds = context.seconds(context.budget.model_seconds)
        try:
            with fail_after(seconds):
                decision = await context.model.complete(
                    "plan", model_input(state, planning=True), timeout=seconds
                )
            plan = Plan.model_validate_json(decision)
        except (ValidationError, ModelOutputError):
            if round_number == 1:
                # Never execute malformed model instructions. Reuse the validated
                # query within the existing authorized scope and tool budget.
                span.error = "invalid_initial_plan_fallback"
                plan = Plan.model_validate(
                    {
                        "action": "tools",
                        "calls": [
                            {"tool": tool, "query": state["query"]}
                            for tool in ("semantic_search", "keyword_search")
                        ],
                    }
                )
                return {"plan": plan, "retrieval_round": round_number}
            # Discard the follow-up plan and finalize only the evidence already gathered.
            span.error = "invalid_refinement_plan"
            return {
                "plan": None,
                "retrieval_round": round_number,
                "limits": state["limits"] | {"planner_output_invalid"},
            }
    return {"plan": plan, "retrieval_round": round_number}


def after_plan(state: AgentState) -> Literal["tool_executor", "finalize"]:
    plan = state["plan"]
    return (
        "tool_executor"
        if state["status"] is None and plan and plan.action == "tools"
        else "finalize"
    )


def safe_params(call):
    import hashlib

    data = call.model_dump(mode="json", exclude_none=True)
    for k in ("query", "keywords"):
        if k in data:
            data[k] = {
                "sha256": hashlib.sha256(str(data[k]).encode()).hexdigest(),
                "length": len(data[k]),
            }
    return data


async def tool_node(
    state: AgentState, runtime: Runtime[RunContext]
) -> dict[str, object]:
    context = runtime.context
    plan = state["plan"]
    assert plan is not None
    catalog = state["evidence"]
    seen = set(state["documents_seen"])
    limits = set(state["limits"])
    methods = set(state["methods"])
    feedback: list[dict[str, object]] = []
    context.round_number = state["retrieval_round"]
    if context.adaptive and not context.corpus_version:
        context.corpus_version = await bounded_io(
            lambda: context.tools.scope_version(context.scope),
            context.seconds(context.budget.tool_seconds),
        )
    for call in plan.calls:
        from app.services.agent.adaptive import fingerprint

        key = fingerprint(call, context.scope, context.corpus_version)
        if context.adaptive and key in context.successful:
            limits.add("duplicate_call")
            break
        if context.attempts >= context.budget.tool_calls:
            limits.add("tool_budget")
            break
        if not await context.still_valid(
            {
                **state,
                "evidence": catalog,
                "documents_seen": seen,
            }
        ):
            return stopped("insufficient_evidence", "source_changed")
        context.attempts += 1
        with context.trace.span(
            "tool_executor",
            state["retrieval_round"],
            context.attempts,
            len(catalog),
            tool=call.tool,
        ) as span:
            span.details = {"params": safe_params(call), "fingerprint": key}
            try:
                result = await bounded_io(
                    partial(context.tools.execute, context.scope, call, catalog),
                    context.seconds(context.budget.tool_seconds),
                )
            except ToolRejected as error:
                span.error = error.code
                limits.add("tool_rejected")
                feedback.append({"tool": call.tool, "error": error.code})
                continue
            except TimeoutError:
                span.error = "tool_timeout"
                limits.add("tool_timeout")
                feedback.append({"tool": call.tool, "error": "tool_timeout"})
                continue
            except Exception:
                span.error = "tool_failed"
                limits.add("tool_failed")
                feedback.append({"tool": call.tool, "error": "tool_failed"})
                continue
            context.successful.add(key)
            span.details["hits"] = [
                {
                    "doc": str(x["citation"].location.document_id),
                    "chunk": str(x["citation"].chunk_id),
                    "score": x["citation"].relevance_score,
                    "evidence": str(x["citation"].evidence_id),
                    "window": x.get("window"),
                }
                for x in result.evidence
            ]
            span.details["documents"] = [
                str(row.get("document_id")) for row in result.documents
            ]
            before = len(catalog)
            for document in result.documents:
                document_id = document.get("document_id")
                if isinstance(document_id, UUID):
                    seen.add(document_id)
            seen.update(
                item["citation"].location.document_id for item in result.evidence
            )
            catalog, truncated = merge_evidence(
                catalog, result.evidence, context.budget
            )
            span.details["added"] = len(catalog) - before
            context.no_gain = context.no_gain + 1 if len(catalog) == before else 0
            limits.update(result.limits)
            if truncated:
                limits.add("evidence_budget")
            methods.add(call.tool)
            entry: dict[str, object] = {
                "tool": call.tool,
                "hits": len(result.evidence),
                "documents": result.documents,
                "next_offset": result.next_offset,
            }
            if isinstance(call, GetLocation):
                entry["location"] = result.evidence[0]["citation"].location.model_dump(
                    mode="json"
                )
            feedback.append(entry)
            span.evidence_count = len(catalog)
            if context.adaptive and context.no_gain >= 2:
                limits.add("no_new_evidence")
                break
    feedback, clipped = bounded_feedback(feedback)
    if clipped:
        limits.add("tool_context_limit")
    return {
        "evidence": catalog,
        "documents_seen": seen,
        "feedback": feedback,
        "limits": limits,
        "methods": methods,
        "tool_call_count": context.attempts,
    }


async def review_node(
    state: AgentState, runtime: Runtime[RunContext]
) -> dict[str, object]:
    context = runtime.context
    with context.trace.span(
        "evidence_review",
        state["retrieval_round"],
        context.attempts,
        len(state["evidence"]),
    ) as span:
        if state["status"] is not None or not await context.still_valid(state):
            span.error = state["error_code"] or "source_changed"
            return stopped("insufficient_evidence", span.error)
        limits = set(state["limits"])
        if context.attempts >= context.budget.tool_calls:
            limits.add("tool_budget")
        if state["retrieval_round"] >= context.budget.rounds:
            limits.add("round_budget")
        return {"limits": limits}


def after_review(state: AgentState) -> Literal["planner", "finalize"]:
    if state["status"] is not None or {"tool_budget", "round_budget"} & state["limits"]:
        return "finalize"
    return "planner"


async def finalize_node(
    state: AgentState, runtime: Runtime[RunContext]
) -> dict[str, object]:
    context = runtime.context
    with context.trace.span(
        "finalize", state["retrieval_round"], context.attempts, len(state["evidence"])
    ) as span:
        if state["status"] is not None:
            return {}
        if not state["evidence"]:
            return stopped("insufficient_evidence", "no_evidence")
        if not await context.still_valid(state):
            span.error = "source_changed"
            return stopped("insufficient_evidence", "source_changed")
        if state["mode"] == "locate":
            return {
                "status": "ok",
                "citations": [item["citation"] for item in state["evidence"]],
            }

        if context.synthesis:
            if context.draft is not None:
                raw = context.draft
            else:
                seconds = context.seconds(context.budget.model_seconds)
                with fail_after(seconds):
                    raw = await context.model.complete(
                        "synthesize",
                        model_input(state, planning=context.adaptive),
                        timeout=seconds,
                    )
            reasons: list[str] = []
            candidates = prepare_claims(raw, state["evidence"], reasons)
            span.details = {"rejections": reasons, "prepared": len(candidates)}
            failure = reasons[0] if reasons else "review_rejected"
            if (
                not candidates
                and failure in {"quote_mismatch", "unknown_evidence", "number_mismatch"}
                and settings.AGENT_MAX_MODEL_REQUESTS >= 5
                and await context.still_valid(state)
            ):
                with context.trace.span(
                    "citation_repair",
                    state["retrieval_round"],
                    context.attempts,
                    len(state["evidence"]),
                ) as repair:
                    repair.error = failure
                    payload = model_input(state, planning=False)
                    payload["repair"] = {
                        "rejected_for": sorted(set(reasons)),
                        "instruction": "Retry once. Use shorter contiguous exact quotes and the matching evidence IDs. Copy line breaks exactly. Omit unsupported claims and numbers. Return empty claims if unsupported.",
                    }
                    seconds = context.seconds(context.budget.model_seconds)
                    with fail_after(seconds):
                        retry = await context.model.complete(
                            "synthesize", payload, timeout=seconds
                        )
                    reasons = []
                    candidates = prepare_claims(retry, state["evidence"], reasons)
                    failure = reasons[0] if reasons else "review_rejected"
                    repair.error = None if candidates else failure

            if candidates and await context.still_valid(state):
                seconds = context.seconds(context.budget.model_seconds)
                with (
                    context.trace.span(
                        "claim_review",
                        state["retrieval_round"],
                        context.attempts,
                        len(state["evidence"]),
                    ),
                    fail_after(seconds),
                ):
                    review = await context.model.complete(
                        "verify",
                        review_input(state["query"], candidates),
                        timeout=seconds,
                    )
                    claims, citations = reviewed_claims(
                        review, candidates, state["evidence"]
                    )
                if claims:
                    from app.services.agent.refusal import no_answer

                    if context.adaptive and no_answer([claim.text for claim in claims]):
                        span.error = "unsupported_absence"
                        return stopped("insufficient_evidence", span.error)
                    return {
                        "status": "ok",
                        "claims": claims,
                        "citations": citations,
                        "answer": "\n".join(claim.text for claim in claims),
                    }
            span.error = failure
            return stopped("insufficient_evidence", span.error)

        seconds = context.seconds(context.budget.model_seconds)
        with fail_after(seconds):
            raw = await context.model.complete(
                "answer", model_input(state, planning=False), timeout=seconds
            )
        result = validate_claims(
            AnswerDraft.model_validate_json(raw), state["evidence"]
        )
        if result is None:
            span.error = "unsupported_claim"
            return stopped("insufficient_evidence", span.error)
        answer, citations = result
        return {"status": "ok", "answer": answer, "citations": citations}


async def validation_node(
    state: AgentState, runtime: Runtime[RunContext]
) -> dict[str, object]:
    context = runtime.context
    with context.trace.span(
        "output_validation",
        state["retrieval_round"],
        context.attempts,
        len(state["evidence"]),
    ) as span:
        if state["status"] != "ok":
            return {}
        if await context.still_valid(state):
            if not context.synthesis or state["mode"] != "search":
                return {}
            verified = await bounded_io(
                partial(
                    context.tools.refine_citations,
                    context.scope,
                    state["citations"],
                    **({"catalog": state["evidence"]} if context.adaptive else {}),
                ),
                context.seconds(context.budget.tool_seconds),
            )
            if verified is not None:
                return {"citations": verified}
        span.error = "source_changed"
        return {
            **stopped("insufficient_evidence", span.error),
            "answer": None,
            "claims": [],
            "citations": [],
        }


def build_graph(
    adaptive=False,
) -> CompiledStateGraph[AgentState, RunContext, AgentState, AgentState]:
    builder: StateGraph[AgentState, RunContext, AgentState, AgentState] = StateGraph(
        AgentState,
        context_schema=RunContext,
    )
    if adaptive:
        from app.services.agent.adaptive import evaluate, first_lookup, route_review

        builder.add_node("turn_zero", first_lookup)
        builder.add_node("evaluate", evaluate)
        builder.add_edge(START, "turn_zero")
        builder.add_edge("turn_zero", "tool_executor")
        builder.add_conditional_edges("evaluate", after_plan)
        builder.add_conditional_edges(
            "evidence_review", route_review, ["evaluate", "finalize"]
        )
    else:
        builder.add_node("planner", plan_node)
        builder.add_edge(START, "planner")
        builder.add_conditional_edges("planner", after_plan)
        builder.add_conditional_edges("evidence_review", after_review)
    builder.add_node("tool_executor", tool_node)
    builder.add_node("evidence_review", review_node)
    builder.add_node("finalize", finalize_node)
    builder.add_node("output_validation", validation_node)
    builder.add_edge("tool_executor", "evidence_review")
    builder.add_edge("finalize", "output_validation")
    builder.add_edge("output_validation", END)
    return builder.compile()
