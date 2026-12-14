"""Internal, single-process CPU service for the pinned local BGE snapshot."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.services.rag.embedding import _load_local_model

MODEL = "BAAI/bge-small-zh-v1.5"
SLOTS = BoundedSemaphore(1)


@asynccontextmanager
async def load(app: FastAPI) -> AsyncIterator[None]:
    import torch

    torch.set_num_threads(2)
    directory = Path(os.environ["BGE_MODEL_DIR"]).resolve()
    app.state.embedding = _load_local_model(directory)
    app.state.embedding.encode(["warmup"], show_progress_bar=False, batch_size=1)
    yield


app = FastAPI(lifespan=load, docs_url=None, redoc_url=None, openapi_url=None)


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str
    input: list[Annotated[str, Field(min_length=1, max_length=3000)]] = Field(
        min_length=1, max_length=32
    )


@app.get("/health")
def health() -> dict[str, object]:
    return {"model": MODEL, "dimension": 512}


@app.post("/v1/embeddings")
def embeddings(request: Batch) -> dict[str, object]:
    if request.model != MODEL:
        raise HTTPException(422, "Unsupported embedding model.")
    if not SLOTS.acquire(timeout=8):
        raise HTTPException(503, "Embedding worker busy.")
    try:
        vectors = app.state.embedding.encode(
            request.input, show_progress_bar=False, batch_size=8
        ).tolist()
    finally:
        SLOTS.release()
    if len(vectors) != len(request.input) or any(
        len(vector) != 512 for vector in vectors
    ):
        raise HTTPException(503, "Unexpected embedding dimension.")
    return {
        "model": MODEL,
        "data": [
            {"index": index, "embedding": vector}
            for index, vector in enumerate(vectors)
        ],
    }
