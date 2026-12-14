from fastapi import APIRouter

from app.api.routes import (
    agent,
    documents,
    hello,
    items,
    login,
    notes,
    private,
    rag,
    reading,
    tasks,
    users,
    utils,
)
from app.core.config import settings

api_router = APIRouter()
api_router.include_router(login.router)
api_router.include_router(users.router)
api_router.include_router(utils.router)
api_router.include_router(items.router)
api_router.include_router(hello.router)
api_router.include_router(documents.router)
api_router.include_router(tasks.router)
api_router.include_router(rag.router)
api_router.include_router(reading.router)
api_router.include_router(notes.router)
api_router.include_router(agent.router)


if settings.ENVIRONMENT == "local":
    api_router.include_router(private.router)
