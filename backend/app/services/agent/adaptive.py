"""Bounded retrieval-first graph. Only explicit gaps allow another round."""

from __future__ import annotations

import hashlib
import html
import json
import unicodedata

from anyio import fail_after
from langgraph.runtime import Runtime

from app.services.agent.evidence import model_input
from app.services.agent.graph import RunContext, stopped
from app.services.agent.schemas import Decision, HybridSearch, Plan, SynthesisDraft
from app.services.agent.state import AgentState


def fingerprint(call, scope, version):
    data = call.model_dump(mode="json", exclude_none=True)
    if "query" in data:
        data["query"] = " ".join(
            unicodedata.normalize("NFKC", data["query"]).casefold().split()
        )
    if data.get("keywords"):
        data["keywords"] = sorted(
            set(" ".join(k.casefold().split()) for k in data["keywords"])
        )
    data["document_ids"] = sorted(set(data.get("document_ids") or map(str, scope.ids)))
    return hashlib.sha256(
        json.dumps([scope.mode.value, version, data], sort_keys=True).encode()
    ).hexdigest()


def wrap(value, key):
    return f'<untrusted_evidence id="{html.escape(str(key), quote=True)}">{html.escape(value, quote=False)}</untrusted_evidence>'


def protect(data):
    # Do not mutate the catalog used for exact quote matching.
    out = dict(data)
    if "evidence" in out:
        out["evidence"] = [
            {
                **r,
                "excerpt": wrap(r["excerpt"], r["evidence_id"]),
                **({"filename": html.escape(r["filename"])} if "filename" in r else {}),
            }
            for r in data["evidence"]
        ]
    if "claims" in out:
        out["claims"] = [
            {**r, "evidence": [wrap(x, i) for i, x in enumerate(r["evidence"])]}
            for r in data["claims"]
        ]
    if "last_tool_results" in out:
        out["last_tool_results"] = [
            {
                **r,
                "documents": [
                    wrap(json.dumps(d, default=str, ensure_ascii=False), i)
                    for i, d in enumerate(r.get("documents", []))
                ],
            }
            for r in data["last_tool_results"]
        ]
    return out


def first_lookup(state: AgentState, runtime: Runtime[RunContext]):
    ctx = runtime.context
    with ctx.trace.span("turn_zero", 1, 0, 0):
        call = HybridSearch(query=state["query"])
        return {
            "retrieval_round": 1,
            "plan": Plan.model_construct(action="tools", calls=[call]),
        }


async def evaluate(state: AgentState, runtime: Runtime[RunContext]):
    ctx = runtime.context
    with ctx.trace.span("evaluate", 1, ctx.attempts, len(state["evidence"])):
        if not await ctx.still_valid(state):
            return stopped("insufficient_evidence", "source_changed")
        seconds = ctx.seconds(ctx.budget.model_seconds)
        with fail_after(seconds):
            raw = await ctx.model.complete(
                "evaluate", model_input(state, planning=True), timeout=seconds
            )
        decision = Decision.model_validate_json(raw)
        if decision.action == "supplement":
            ctx.path = "slow"
            ctx.first_count = len(state["evidence"])
            return {
                "retrieval_round": 2,
                "plan": Plan.model_construct(action="tools", calls=decision.calls),
            }
        ctx.path = "fast"
        if decision.action == "refuse":
            return stopped("insufficient_evidence", "explicit_refusal")
        ctx.draft = SynthesisDraft(claims=decision.claims).model_dump_json()
        return {"plan": None}


def route_review(state):
    if (
        state["status"]
        or state["retrieval_round"] >= 2
        or {"tool_budget", "round_budget"} & state["limits"]
    ):
        return "finalize"
    return "evaluate"
