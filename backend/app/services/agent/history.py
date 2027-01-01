"""Private, bounded run history with live authorization before result disclosure."""

import json
from datetime import datetime
from uuid import UUID

from pydantic import TypeAdapter
from sqlmodel import Session, col, select

from app.models import AgentRun, Document, DocumentText, get_datetime_utc
from app.services.agent.runtime import AgentExecution
from app.services.agent.schemas import (
    AgentRequest,
    LocateResult,
    SearchResult,
    StrictModel,
)
from app.services.agent.trace import TraceEvent
from app.services.document_access import DocumentScope, document_read_filter

MAX_RESULT_BYTES = 140_000
MAX_TRACE_EVENTS = 32
ScopeSources = TypeAdapter(list[UUID])
SourceVersions = TypeAdapter(dict[UUID, str | None])


class RunSummary(StrictModel):
    id: UUID
    mode: str
    query: str
    status: str
    duration_ms: int
    tool_call_count: int
    error_code: str | None
    created_at: datetime
    completed_at: datetime


class RunPage(StrictModel):
    data: list[RunSummary]
    next_offset: int | None = None


class RunDetail(RunSummary):
    scope: str
    result: SearchResult | LocateResult | None = None
    trace: list[TraceEvent]
    invalidated_reason: str | None = None


def _legacy_event(event: TraceEvent):
    # Old images reject extra fields and new literal tool names. Leave the
    # original public history schema readable across a rollback.
    data = event.model_dump(mode="json", exclude={"details"})
    if event.tool_name in ("hybrid_search", "locate_exact_text"):
        data["tool_name"] = None
    return data


def store_run(
    session: Session,
    owner: UUID,
    request: AgentRequest,
    created_at: datetime,
    run: AgentExecution,
) -> AgentRun:
    result = run.result.model_dump(mode="json")
    if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_RESULT_BYTES:
        result = {}
    record = AgentRun(
        id=run.result.run_id,
        owner_id=owner,
        mode=request.mode,
        query=request.query,
        status=run.result.status,
        scope_json=request.model_dump(mode="json", exclude={"query", "mode"}),
        sources_json={
            "ids": sorted(map(str, run.source_ids)),
            "versions": {str(key): value for key, value in run.versions},
        },
        result_json=result,
        trace_json=[_legacy_event(e) for e in run.trace[:MAX_TRACE_EVENTS]],
        trace_v1_json=[
            event.model_dump(mode="json") for event in run.trace[:MAX_TRACE_EVENTS]
        ],
        duration_ms=run.result.duration_ms,
        tool_call_count=run.result.tool_call_count,
        error_code=run.result.error_code,
        created_at=created_at,
        completed_at=get_datetime_utc(),
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


def owner_run(session: Session, actor: UUID, run_id: UUID) -> AgentRun | None:
    return session.exec(
        select(AgentRun).where(AgentRun.owner_id == actor, AgentRun.id == run_id)
    ).first()


def list_runs(session: Session, actor: UUID, offset: int, limit: int) -> RunPage:
    rows = session.exec(
        select(AgentRun)
        .where(AgentRun.owner_id == actor)
        .order_by(col(AgentRun.created_at).desc(), col(AgentRun.id).desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return RunPage(
        data=[
            RunSummary.model_validate(row, from_attributes=True) for row in rows[:limit]
        ],
        next_offset=offset + limit if len(rows) > limit else None,
    )


def _result_visibility(session: Session, record: AgentRun) -> str | None:
    if not record.result_json:
        return "result_limit"
    if record.status != "ok":
        return None
    ids = set(ScopeSources.validate_python(record.sources_json["ids"]))
    versions = SourceVersions.validate_python(record.sources_json["versions"])
    requested_scope = str(record.scope_json["scope"])
    scope = (
        DocumentScope.ALL
        if requested_scope == "custom"
        else DocumentScope(requested_scope)
    )
    current = dict(
        session.exec(
            select(Document.id, col(DocumentText.text_revision))
            .outerjoin(DocumentText, col(DocumentText.document_id) == col(Document.id))
            .where(
                col(Document.id).in_(ids), document_read_filter(record.owner_id, scope)
            )
        ).all()
    )
    if set(current) != ids:
        return "source_access_changed"
    if any(current.get(doc_id) != revision for doc_id, revision in versions.items()):
        return "source_revision_changed"
    return None


def run_detail(session: Session, record: AgentRun) -> RunDetail:
    reason = _result_visibility(session, record)
    summary = RunSummary.model_validate(record, from_attributes=True)
    result = None
    if reason is None:
        schema = SearchResult if record.mode == "search" else LocateResult
        result = schema.model_validate(record.result_json)
    return RunDetail(
        **summary.model_dump(),
        scope=str(record.scope_json["scope"]),
        result=result,
        invalidated_reason=reason,
        trace=[]
        if reason
        else [
            TraceEvent.model_validate(
                {k: v for k, v in event.items() if k != "details"}
            )
            for event in (record.trace_v1_json or record.trace_json)
        ],
    )
