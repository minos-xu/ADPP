"""Embedding is separate from chat completion; normalize all vectors at the boundary."""

import math
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from threading import Lock
from typing import Protocol, cast

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import settings

_model_lock = Lock()
BATCH_SIZE = 32


class EmbeddingError(RuntimeError):
    pass


class EmbeddingItem(BaseModel):
    index: int
    embedding: list[float]


class EmbeddingResponse(BaseModel):
    data: list[EmbeddingItem]


class ArrayResult(Protocol):
    def tolist(self) -> list[list[float]]: ...


class LocalModel(Protocol):
    def encode(
        self, texts: list[str], *, show_progress_bar: bool, batch_size: int
    ) -> ArrayResult: ...


@lru_cache(maxsize=1)
def _load_local_model(path: Path) -> LocalModel:
    if not path.is_dir():
        raise EmbeddingError("Local embedding snapshot directory is missing.")
    try:
        module = import_module("sentence_transformers")
        return cast(
            LocalModel,
            module.SentenceTransformer(
                str(path), device="cpu", local_files_only=True, trust_remote_code=False
            ),
        )
    except (ImportError, OSError, ValueError, RuntimeError):
        raise EmbeddingError("Could not load the local embedding model.") from None


class EmbeddingService:
    @property
    def model_key(self) -> str:
        return f"{settings.RAG_EMBEDDING_BACKEND}:{settings.RAG_EMBEDDING_MODEL}"

    def embed_query(self, question: str) -> list[float]:
        if settings.RAG_EMBEDDING_MODEL == "BAAI/bge-small-zh-v1.5":
            question = "为这个句子生成表示以用于检索相关文章：" + question
        if settings.RAG_EMBEDDING_MODEL == "intfloat/multilingual-e5-small":
            return self._embed(["query: " + question])[0]
        return self._embed([question])[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if settings.RAG_EMBEDDING_MODEL == "intfloat/multilingual-e5-small":
            texts = ["passage: " + t for t in texts]
        return self._embed(texts)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        output = []
        for offset in range(0, len(texts), BATCH_SIZE):
            batch = texts[offset : offset + BATCH_SIZE]
            vectors = self._encode_batch(batch)
            if len(vectors) != len(batch):
                raise EmbeddingError(
                    "Embedding response count did not match the batch."
                )
            for vector in vectors:
                magnitude = math.hypot(*vector)
                if (
                    len(vector) != settings.RAG_EMBEDDING_DIMENSION
                    or not math.isfinite(magnitude)
                    or magnitude == 0
                ):
                    raise EmbeddingError("Invalid embedding vector or dimension.")
                output.append([value / magnitude for value in vector])
        return output

    def _encode_batch(self, texts: list[str]) -> list[list[float]]:
        if settings.RAG_EMBEDDING_BACKEND == "local":
            path = settings.RAG_EMBEDDING_MODEL_PATH
            if path is None:
                raise EmbeddingError(
                    "Set RAG_EMBEDDING_MODEL_PATH to a local snapshot."
                )
            with _model_lock:
                model = _load_local_model(path.resolve())
            try:
                return model.encode(
                    texts, show_progress_bar=False, batch_size=BATCH_SIZE
                ).tolist()
            except (OSError, ValueError, RuntimeError):
                raise EmbeddingError("Local embedding inference failed.") from None

        base = settings.RAG_EMBEDDING_BASE_URL
        if settings.RAG_EMBEDDING_BACKEND != "api" or base is None:
            raise EmbeddingError("Embedding is not configured.")
        headers = {}
        if settings.RAG_EMBEDDING_API_KEY is not None:
            headers["Authorization"] = (
                "Bearer " + settings.RAG_EMBEDDING_API_KEY.get_secret_value()
            )
        try:
            response = httpx.post(
                str(base).rstrip("/") + "/embeddings",
                json={"model": settings.RAG_EMBEDDING_MODEL, "input": texts},
                headers=headers,
                timeout=settings.RAG_EMBEDDING_TIMEOUT,
                follow_redirects=False,
            )
            response.raise_for_status()
            data = sorted(
                EmbeddingResponse.model_validate_json(response.content).data,
                key=lambda item: item.index,
            )
        except httpx.TimeoutException:
            raise EmbeddingError("Embedding service timed out.") from None
        except (httpx.HTTPError, ValidationError):
            raise EmbeddingError("Embedding service returned an error.") from None
        if [x.index for x in data] != list(range(len(texts))):
            raise EmbeddingError("Embedding response indexes did not match the batch.")
        return [item.embedding for item in data]
