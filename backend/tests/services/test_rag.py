import json
from itertools import pairwise
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import HttpUrl
from sqlmodel import Session, select

from app import worker
from app.core.config import settings
from app.core.db import engine
from app.document_schemas import DocumentSummary
from app.models import DocumentChunk
from app.services import processing
from app.services.llm import TransientLLMError
from app.services.rag import rag_service
from app.services.rag.chunking import split_text
from app.services.rag.embedding import EmbeddingError, EmbeddingService
from app.services.rag.prompt_builder import build_prompt
from app.services.rag.reindex import reindex_document
from app.services.rag.schemas import AnswerDraft, Source


@pytest.mark.parametrize(
    "text",
    [
        "",
        "  \n\n ",
        "短文中文。\n\n这是第二段。",
        "English paragraph.\n\nNext one.",
        "长" * 130,
    ],
)
def test_chunks_preserve_text_and_offsets(text):
    chunks = list(split_text(text, 24, 4))
    if not text.strip():
        assert chunks == []
        return
    assert chunks
    assert all(
        0 < len(c.content) <= 24 and text[c.start : c.end] == c.content for c in chunks
    )
    assert chunks[0].start == 0 and chunks[-1].end == len(text)
    assert all(a.start < b.start and b.start <= a.end + 3 for a, b in pairwise(chunks))
    if len(text) > 120:
        assert chunks[0].end - chunks[1].start == 4


def test_embedding_batches_and_empty(monkeypatch):
    monkeypatch.setattr(settings, "RAG_EMBEDDING_BACKEND", "api")
    monkeypatch.setattr(settings, "RAG_EMBEDDING_DIMENSION", 2)
    monkeypatch.setattr(
        settings, "RAG_EMBEDDING_BASE_URL", HttpUrl("http://embedding.test/v1")
    )
    calls = []

    def post(url, **kwargs):
        assert url == "http://embedding.test/v1/embeddings"
        count = len(kwargs["json"]["input"])
        calls.append(count)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "data": [
                    {"index": i, "embedding": [3, 4]} for i in reversed(range(count))
                ]
            },
        )

    monkeypatch.setattr("app.services.rag.embedding.httpx.post", post)
    api = EmbeddingService()
    assert api.embed_texts([]) == []
    assert api.embed_texts(["text"] * 33) == [[0.6, 0.8]] * 33
    assert calls == [32, 1]


@pytest.mark.parametrize("vectors", [[[1.0]], [[0, 0]], [[float("inf"), 0]], []])
def test_bad_vectors(monkeypatch, vectors):
    monkeypatch.setattr(settings, "RAG_EMBEDDING_DIMENSION", 2)
    monkeypatch.setattr(EmbeddingService, "_encode_batch", lambda *_: vectors)
    with pytest.raises(EmbeddingError):
        EmbeddingService().embed_query("test")


def test_embedding_timeout(monkeypatch):
    monkeypatch.setattr(settings, "RAG_EMBEDDING_BACKEND", "api")
    monkeypatch.setattr(
        settings, "RAG_EMBEDDING_BASE_URL", HttpUrl("http://embedding.test/v1")
    )

    def post(*_args, **_kwargs):
        raise httpx.ReadTimeout("provider details")

    monkeypatch.setattr("app.services.rag.embedding.httpx.post", post)
    with pytest.raises(EmbeddingError, match="timed out"):
        EmbeddingService().embed_texts(["x"])


def headers(client):
    email = f"{uuid4().hex}@example.com"
    password = "rag-only-test-password"
    response = client.post(
        "/api/v1/users/signup", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    token = client.post(
        "/api/v1/login/access-token", data={"username": email, "password": password}
    )
    return {"Authorization": "Bearer " + token.json()["access_token"]}, UUID(
        response.json()["id"]
    )


@pytest.fixture
def rag_mock(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path)
    monkeypatch.setattr(settings, "RAG_EMBEDDING_BACKEND", "api")
    monkeypatch.setattr(settings, "RAG_EMBEDDING_DIMENSION", 3)
    monkeypatch.setattr(settings, "RAG_MIN_SCORE", 0.5)
    monkeypatch.setattr(settings, "RAG_CHUNK_SIZE", 100)
    monkeypatch.setattr(settings, "RAG_CHUNK_OVERLAP", 15)
    monkeypatch.setattr(settings, "LLM_VALIDATION_RUN_ID", None)
    monkeypatch.setattr(
        processing, "publish_processing_task", lambda *_args, **_kw: None
    )

    def encode(_service, texts):
        return [
            [1, 0, 0]
            if "orchard" in t.casefold()
            else [0, 1, 0]
            if "budget" in t.casefold()
            else [0, 0, 1]
            for t in texts
        ]

    monkeypatch.setattr(EmbeddingService, "_encode_batch", encode)
    monkeypatch.setattr(
        worker,
        "summarize_document",
        lambda _: DocumentSummary(
            summary="test summary",
            key_points=["test"],
            key_information={"document_type": "memo", "main_topic": "test"},
        ),
    )
    calls = []

    def complete(prompt, data, _schema):
        assert "untrusted" in prompt
        calls.append(data)
        return AnswerDraft(answer="Based on the evidence [1]", citations=[1]), None

    monkeypatch.setattr(rag_service, "complete_json", complete)
    return calls


def upload(client, auth, text):
    result = client.post(
        "/api/v1/documents/upload",
        headers=auth,
        files={"file": ("source.md", text.encode())},
    )
    assert result.status_code == 202
    return result.json()


def ask(client, auth, question="orchard", **options):
    return client.post(
        "/api/v1/rag/query", headers=auth, json={"question": question, **options}
    )


def chunk_rows(document_id):
    with Session(engine) as session:
        return session.exec(
            select(DocumentChunk).where(DocumentChunk.document_id == UUID(document_id))
        ).all()


def test_index_search_permissions_and_restart(client, rag_mock, monkeypatch):
    auth, _ = headers(client)
    other, _ = headers(client)
    primary = upload(client, auth, "Orchard planted 37 trees.")
    sibling = upload(client, auth, "Orchard planted 48 shrubs.")
    secondary = upload(client, auth, "Budget approved 19 credits.")
    private = upload(client, other, "Orchard CONFIDENTIAL.")
    original_parser = worker.parse_document
    parsed = []

    def parse(*args):
        parsed.append(args)
        return original_parser(*args)

    monkeypatch.setattr(worker, "parse_document", parse)
    for item in [primary, sibling, secondary, private]:
        worker.process_document(item["task_id"])
    worker.process_document(primary["task_id"])
    assert len(parsed) == 4 and len(chunk_rows(primary["document_id"])) == 1

    # New API client and Sessions use only the persisted rows.
    with TestClient(client.app) as restarted:
        answer = ask(restarted, auth, document_ids=[primary["document_id"]]).json()
        assert answer["sources"][0]["document_id"] == primary["document_id"]
        assert answer["sources"][0]["excerpt"] == "Orchard planted 37 trees."
        assert answer["sources"][0]["retrieval_score"] == 1
        result = ask(restarted, auth, top_k=1)
        assert result.status_code == 200
        assert len(rag_mock[-1]["sources"]) == 1
        assert result.json()["sources"][0]["document_id"] in {
            primary["document_id"],
            sibling["document_id"],
        }
        assert (
            ask(
                restarted,
                auth,
                document_ids=[primary["document_id"], private["document_id"]],
            ).status_code
            == 404
        )
        assert ask(restarted, auth, document_ids=[str(uuid4())]).status_code == 404
        assert (
            ask(restarted, {}, document_ids=[private["document_id"]]).status_code == 401
        )
        assert ask(restarted, auth, question="     ").status_code == 422
        assert ask(restarted, auth, top_k=13).status_code == 422
        assert ask(restarted, auth, document_ids=[]).status_code == 422
        calls = len(rag_mock)
        assert ask(restarted, auth, question="astronomy").json()["sources"] == []
        assert len(rag_mock) == calls
    assert all("CONFIDENTIAL" not in json.dumps(payload) for payload in rag_mock)


def test_reindex_and_cascade_delete(client, rag_mock, monkeypatch):
    auth, owner = headers(client)
    other, wrong_owner = headers(client)
    own = upload(client, auth, "Orchard record.")
    private = upload(client, other, "Orchard private record.")
    monkeypatch.setattr(settings, "RAG_EMBEDDING_BACKEND", "disabled")
    worker.process_document(own["task_id"])
    monkeypatch.setattr(settings, "RAG_EMBEDDING_BACKEND", "api")
    worker.process_document(private["task_id"])
    assert ask(client, auth).json()["sources"] == []
    assert not rag_mock and not chunk_rows(own["document_id"])
    with pytest.raises(ValueError, match="No processed"):
        reindex_document(UUID(own["document_id"]), wrong_owner)
    for _ in range(2):
        assert reindex_document(UUID(own["document_id"]), owner) == 1
        assert len(chunk_rows(own["document_id"])) == 1
    assert ask(client, auth).json()["sources"]
    assert (
        client.delete(
            f"/api/v1/documents/{own['document_id']}", headers=auth
        ).status_code
        == 204
    )
    assert not chunk_rows(own["document_id"]) and chunk_rows(private["document_id"])
    assert ask(client, auth).json()["sources"] == []


def test_worker_retry_and_index_failure_are_independent(client, rag_mock, monkeypatch):
    auth, _ = headers(client)
    result = upload(client, auth, "Orchard record.")
    summarize = worker.summarize_document

    def fail(_):
        raise TransientLLMError("timeout")

    monkeypatch.setattr(worker, "summarize_document", fail)
    monkeypatch.setattr(worker, "publish_processing_task", lambda *_args, **_kw: None)
    worker.process_document(result["task_id"])
    assert not chunk_rows(result["document_id"])
    monkeypatch.setattr(worker, "summarize_document", summarize)

    def embedding_failed(*_args):
        raise EmbeddingError("Embedding unavailable.")

    monkeypatch.setattr(EmbeddingService, "_encode_batch", embedding_failed)
    worker.process_document(result["task_id"], 1)
    task = client.get(f"/api/v1/tasks/{result['task_id']}", headers=auth).json()
    doc = client.get(f"/api/v1/documents/{result['document_id']}", headers=auth).json()
    assert task["status"] == "succeeded" and task["retry_count"] == 1
    assert doc["rag_index_status"] == "failed"
    assert doc["rag_index_error"] == "Embedding unavailable."
    assert ask(client, auth).json()["sources"] == []
    assert not rag_mock and not chunk_rows(result["document_id"])


@pytest.mark.parametrize("failure", ["timeout", "invalid citations"])
def test_generation_failure(client, failure, rag_mock, monkeypatch):
    auth, _ = headers(client)
    result = upload(client, auth, "Orchard record.")
    worker.process_document(result["task_id"])
    assert ask(client, auth).status_code == 200 and len(rag_mock) == 1

    def fail(*_args):
        if failure == "timeout":
            raise TransientLLMError("timeout")
        return AnswerDraft(answer="hallucinated [9]", citations=[9]), None

    monkeypatch.setattr(rag_service, "complete_json", fail)
    assert ask(client, auth).status_code == (503 if failure == "timeout" else 502)


def test_prompt_bounds_keep_citations_aligned(monkeypatch):
    monkeypatch.setattr(settings, "RAG_MAX_CONTEXT_CHARS", 150)
    source = Source(
        document_id=uuid4(),
        filename="example.md",
        chunk_index=0,
        start_offset=0,
        end_offset=400,
        excerpt="大" * 400,
        retrieval_score=0.9,
    )
    data, citations = build_prompt(
        "question",
        [source, source.model_copy(update={"excerpt": "short", "end_offset": 5})],
    )
    assert len(json.dumps(data, ensure_ascii=False)) <= 150
    assert [c.citation for c in citations] == [1]
    assert citations[0].excerpt == "short"
