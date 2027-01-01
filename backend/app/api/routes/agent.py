"""JWT-authenticated, synchronous-response API for the document agent."""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from threading import Lock
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from anyio import CancelScope
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.core.db import engine
from app.models import get_datetime_utc
from app.services.agent import history
from app.services.agent.planner import AgentModel, OpenAIJSONModel, Purpose
from app.services.agent.runtime import AgentExecution, DocumentAgent
from app.services.agent.schemas import AgentInput, AgentRequest, Mode
from app.services.agent.tools import DocumentTools, ScopeDenied
from app.services.rag.embedding import EmbeddingService
from app.services.release_policy import PolicyDenied, acquire_agent, release_agent

router = APIRouter(prefix="/agent", tags=["agent"])
NO_STORE = {"Cache-Control": "private, no-store"}
_active: set[UUID] = set()
_lock = Lock()
_tools = DocumentTools(engine, EmbeddingService())


def get_actor(current_user: CurrentUser, session: SessionDep) -> UUID:
    actor = current_user.id
    session.close()
    return actor


Actor = Annotated[UUID, Depends(get_actor)]


async def get_agent_model(actor: Actor) -> AsyncIterator[AgentModel]:
    async with httpx.AsyncClient(trust_env=False) as client:
        yield ModelTransport(OpenAIJSONModel(client, actor))


class ModelTransport:
    def __init__(self, model: AgentModel) -> None:
        self.model = model
        self.attempts = 0

    async def complete(
        self, purpose: Purpose, data: dict[str, object], *, timeout: float
    ) -> str:
        if self.attempts >= settings.AGENT_MAX_MODEL_REQUESTS:
            raise PolicyDenied("agent_model_limit")
        self.attempts += 1
        return await self.model.complete(purpose, data, timeout=timeout)


Model = Annotated[AgentModel, Depends(get_agent_model)]


@contextmanager
def reserve(actor: UUID) -> Iterator[None]:
    with _lock:
        if actor in _active or len(_active) >= 2:
            raise HTTPException(
                429,
                {"code": "agent_busy"},
                headers={**NO_STORE, "Retry-After": "2"},
            )
        _active.add(actor)
    try:
        yield
    finally:
        with _lock:
            _active.remove(actor)


@asynccontextmanager
async def reserve_request(actor: UUID) -> AsyncIterator[None]:
    if not settings.RELEASE_GUARDS_ENABLED:
        with reserve(actor):
            yield
        return
    lease = await run_in_threadpool(acquire_agent, actor)
    try:
        yield
    finally:
        with CancelScope(shield=True):
            await run_in_threadpool(release_agent, lease)


def missing() -> HTTPException:
    return HTTPException(404, {"code": "not_found"}, headers=NO_STORE)


def save_execution(
    actor: UUID, request: AgentRequest, started: datetime, execution: AgentExecution
) -> history.RunDetail:
    with Session(engine) as session:
        try:
            row = history.store_run(session, actor, request, started, execution)
        except IntegrityError:
            raise missing() from None
        return history.run_detail(session, row)


async def execute(
    body: AgentInput, mode: Mode, actor: UUID, model: AgentModel, response: Response
) -> history.RunDetail:
    if mode == "search" and body.match_mode == "literal":
        raise HTTPException(422, {"code": "invalid_match_mode"}, headers=NO_STORE)
    request = AgentRequest(**body.model_dump(), mode=mode)
    async with reserve_request(actor):
        started = get_datetime_utc()
        try:
            run_id = uuid4()
            response.headers["X-ADPP-Run-Id"] = str(run_id)
            run = await DocumentAgent(
                _tools,
                model,
                synthesis=True,
                adaptive=(settings.ADPP_ADAPTIVE and mode == "search"),
            ).run(actor, request, run_id=run_id)
        except ScopeDenied:
            raise missing() from None
        return await run_in_threadpool(save_execution, actor, request, started, run)


@router.post("/search")
async def search(
    body: AgentInput, actor: Actor, model: Model, response: Response
) -> history.RunDetail:
    response.headers.update(NO_STORE)
    return await execute(body, "search", actor, model, response)


@router.post("/locate")
async def locate(
    body: AgentInput, actor: Actor, model: Model, response: Response
) -> history.RunDetail:
    response.headers.update(NO_STORE)
    return await execute(body, "locate", actor, model, response)


@router.get("/runs")
def runs(
    actor: Actor,
    response: Response,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Annotated[int, Query(ge=1, le=40)] = 20,
) -> history.RunPage:
    response.headers.update(NO_STORE)
    with Session(engine) as session:
        return history.list_runs(session, actor, offset, limit)


@router.get("/runs/{run_id}")
def detail(run_id: UUID, actor: Actor, response: Response) -> history.RunDetail:
    response.headers.update(NO_STORE)
    with Session(engine) as session:
        row = history.owner_run(session, actor, run_id)
        if row is None:
            raise missing()
        return history.run_detail(session, row)


@router.delete("/runs/{run_id}", status_code=204)
def remove(run_id: UUID, actor: Actor) -> Response:
    with Session(engine) as session:
        row = history.owner_run(session, actor, run_id)
        if row is None:
            raise missing()
        session.delete(row)
        session.commit()
    return Response(status_code=204, headers=NO_STORE)
