"""Internal, single-process CPU service for the pinned local E5 snapshot."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated

import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from transformers import AutoModel, AutoTokenizer


class _load_local_model:
    def __init__(self, directory):
        self.tok = AutoTokenizer.from_pretrained(directory, local_files_only=True)
        self.net = AutoModel.from_pretrained(
            directory, local_files_only=True, use_safetensors=True
        ).eval()

    @torch.inference_mode()
    def encode(self, texts, *, batch_size, show_progress_bar=False):
        out = []
        for start in range(0, len(texts), batch_size):
            data = self.tok(
                texts[start : start + batch_size],
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            )
            hidden = self.net(**data).last_hidden_state
            mask = data.attention_mask.unsqueeze(-1)
            out.append(
                torch.nn.functional.normalize(
                    (hidden * mask).sum(1) / mask.sum(1), dim=1
                )
            )
        return torch.cat(out)


MODEL = "intfloat/multilingual-e5-small"
SLOTS = BoundedSemaphore(1)


@asynccontextmanager
async def load(app: FastAPI) -> AsyncIterator[None]:
    import torch

    torch.set_num_threads(2)
    directory = Path(os.environ["BGE_MODEL_DIR"]).resolve()
    app.state.embedding = _load_local_model(directory)
    # Warm representative CJK, Latin, padding and both supported batch shapes.
    app.state.embedding.encode(
        ["query: 中英 t-SNE 404"], show_progress_bar=False, batch_size=1
    )
    app.state.embedding.encode(
        ["passage: " + "模型 retrieval " * 40, "query: document"],
        show_progress_bar=False,
        batch_size=2,
    )
    yield


app = FastAPI(lifespan=load, docs_url=None, redoc_url=None, openapi_url=None)


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str
    input: list[Annotated[str, Field(min_length=1, max_length=3010)]] = Field(
        min_length=1, max_length=32
    )


@app.get("/health")
def health() -> dict[str, object]:
    return {"model": MODEL, "dimension": 384}


@app.post("/v1/embeddings")
def embeddings(request: Batch) -> dict[str, object]:
    if request.model != MODEL:
        raise HTTPException(422, "Unsupported embedding model.")
    if not SLOTS.acquire(timeout=8):
        raise HTTPException(503, "Embedding worker busy.")
    try:
        vectors = app.state.embedding.encode(
            request.input, show_progress_bar=False, batch_size=2
        ).tolist()
    finally:
        SLOTS.release()
    if len(vectors) != len(request.input) or any(
        len(vector) != 384 for vector in vectors
    ):
        raise HTTPException(503, "Unexpected embedding dimension.")
    return {
        "model": MODEL,
        "data": [
            {"index": index, "embedding": vector}
            for index, vector in enumerate(vectors)
        ],
    }
