"""Agent API and history authorization against isolated PostgreSQL."""

import json
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.routes import agent as routes
from app.core.db import engine
from app.core.security import create_access_token
from app.main import app
from app.models import AgentRun, Document, DocumentText
from app.services.agent.tools import DocumentTools
from tests.services.test_document_agent import (
    DOCX,
    FINISH,
    NOTE,
    PDF,
    Corpus,
    FixedEmbedding,
)
from tests.services.test_document_agent import (
    corpus as corpus_fixture,  # noqa: F401 - shared corpus pytest fixture
)

shared_corpus = corpus_fixture


@pytest.fixture(name="corpus", scope="module")
def use_corpus(shared_corpus):
    return shared_corpus


def auth(actor):
    return {
        "Authorization": "Bearer " + create_access_token(actor, timedelta(minutes=5))
    }


class Model:
    def __init__(self, *, verify=True, forged=False, timeout=False):
        self.inputs = []
        self.verify = verify
        self.forged = forged
        self.timeout = timeout

    async def complete(self, purpose, data, *, timeout):
        self.inputs.append((purpose, data))
        if self.timeout:
            raise TimeoutError
        if purpose == "plan":
            if data["evidence"]:
                return json.dumps(FINISH)
            return json.dumps(
                {
                    "action": "tools",
                    "calls": [
                        {"tool": "keyword_search", "query": "Calibrated evidence"},
                        {"tool": "keyword_search", "query": "Verified observations"},
                    ],
                }
            )
        if purpose == "synthesize":
            ref_sources = data["evidence"]
            snippets = ("Calibrated evidence", "Verified observations")
            refs = [
                {"evidence_id": item["evidence_id"], "quote": snippets[index]}
                for index, item in enumerate(ref_sources)
            ]
            if self.forged:
                refs[0]["quote"] = "Forged content"
            return json.dumps(
                {
                    "claims": [
                        {
                            "kind": "analysis",
                            "text": "Calibration and observation address different steps.",
                            "references": refs,
                        }
                    ]
                }
            )
        assert purpose == "verify"
        return json.dumps({"approved": [1] if self.verify else []})


@pytest.fixture
def model(monkeypatch):
    mock = Model()
    app.dependency_overrides[routes.get_agent_model] = lambda: mock
    monkeypatch.setattr(routes, "_tools", DocumentTools(engine, FixedEmbedding()))
    try:
        yield mock
    finally:
        app.dependency_overrides.pop(routes.get_agent_model, None)


def test_requires_jwt_and_validated_scope(
    client: TestClient, corpus: Corpus, model: Model
):
    endpoint = "/api/v1/agent/search"
    base = {"query": "Compare"}
    assert client.post(endpoint, json=base).status_code == 401
    for invalid in (
        {"scope": "custom"},
        {"scope": "custom", "document_ids": []},
        {"owner_id": str(corpus.bob)},
        {"match_mode": "literal"},
    ):
        assert (
            client.post(
                endpoint, headers=auth(corpus.alice), json={**base, **invalid}
            ).status_code
            == 422
        )
    assert (
        client.post(
            endpoint,
            headers=auth(corpus.alice),
            json={
                **base,
                "scope": "custom",
                "document_ids": [str(corpus.bob_doc)],
            },
        ).status_code
        == 404
    )
    assert not model.inputs


def compare(client: TestClient, corpus: Corpus):
    return client.post(
        "/api/v1/agent/search",
        headers=auth(corpus.alice),
        json={
            "query": "Compare document approaches.",
            "scope": "custom",
            "document_ids": [str(corpus.pdf), str(corpus.docx)],
        },
    )


def test_synthesis_history_acl_and_delete(
    client: TestClient, corpus: Corpus, model: Model
):
    response = compare(client, corpus)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    result = body["result"]
    assert result["status"] == "ok" and result["coverage"]["scoped_documents"] == 2
    claim = result["claims"][0]
    assert claim["text"] not in (PDF, DOCX) and len(claim["evidence_ids"]) == 2
    assert [
        source["location"]["source_locator"]["kind"] for source in result["citations"]
    ] == ["page", "paragraph"]
    assert all(
        source["location"]["anchor"]["quote"] == source["excerpt"]
        for source in result["citations"]
    )
    assert NOTE not in str(model.inputs) and NOTE not in response.text

    history = "/api/v1/agent/runs"
    path = history + "/" + body["id"]
    for actor in (corpus.admin, corpus.bob):
        assert client.get(path, headers=auth(actor)).status_code == 404
        assert client.delete(path, headers=auth(actor)).status_code == 404
    mine = client.get(history, headers=auth(corpus.alice)).json()
    assert any(row["id"] == body["id"] and "result" not in row for row in mine["data"])
    assert (
        client.get(path, headers=auth(corpus.alice)).json()["result"]["answer"]
        == claim["text"]
    )
    assert client.delete(path, headers=auth(corpus.alice)).status_code == 204
    assert client.get(path, headers=auth(corpus.alice)).status_code == 404


@pytest.mark.parametrize("flag", ["forged", "unsupported", "timeout"])
def test_refuses_or_reports_failure(
    client: TestClient, corpus: Corpus, model: Model, flag
):
    model.forged = flag == "forged"
    model.verify = flag != "unsupported"
    model.timeout = flag == "timeout"
    result = compare(client, corpus).json()["result"]
    assert result["status"] == (
        "timed_out" if model.timeout else "insufficient_evidence"
    )
    assert not result["answer"] and not result["citations"]


@pytest.mark.usefixtures("model")
@pytest.mark.parametrize("restriction", ["access", "revision"])
def test_historical_result_revalidated(client: TestClient, corpus: Corpus, restriction):
    path = "/api/v1/agent/runs/" + compare(client, corpus).json()["id"]
    with Session(engine) as session:
        doc = session.get(Document, corpus.pdf)
        snapshot = session.get(DocumentText, corpus.pdf)
        assert doc and snapshot
        revision = snapshot.text_revision
        if restriction == "access":
            doc.visibility = "private"
        else:
            snapshot.text_revision = "a" * 64
        session.commit()
    try:
        result = client.get(path, headers=auth(corpus.alice)).json()
        assert result["result"] is None and result["trace"] == []
        assert result["invalidated_reason"] == f"source_{restriction}_changed"
    finally:
        with Session(engine) as session:
            doc = session.get(Document, corpus.pdf)
            snapshot = session.get(DocumentText, corpus.pdf)
            assert doc and snapshot
            doc.visibility = "public"
            snapshot.text_revision = revision
            session.commit()


def test_literal_scope_and_coverage(client: TestClient, corpus: Corpus, model: Model):
    endpoint = "/api/v1/agent/locate"
    request = {
        "query": "Calibrated evidence",
        "match_mode": "literal",
        "scope": "custom",
        "document_ids": [str(corpus.pdf), str(corpus.docx)],
    }
    result = client.post(endpoint, headers=auth(corpus.alice), json=request).json()[
        "result"
    ]
    assert result["matched_count"] == 1 and result["coverage"]["exhaustive"]
    assert result["coverage"]["scanned_documents"] == 2
    match = result["documents"][0]["matches"][0]
    assert (
        match["location"]["page_number"] == 1
        and match["location"]["anchor"]["quote"] == "Calibrated evidence"
    )
    with Session(engine) as session:
        snapshot = session.get(DocumentText, corpus.pdf)
        assert snapshot
        snapshot.truncated = True
        session.commit()
    try:
        short = client.post(endpoint, headers=auth(corpus.alice), json=request).json()[
            "result"
        ]
        assert not short["coverage"]["exhaustive"] and short["truncated"]
        assert "snapshot_truncated" in short["coverage"]["limits"]
    finally:
        with Session(engine) as session:
            snapshot = session.get(DocumentText, corpus.pdf)
            assert snapshot
            snapshot.truncated = False
            session.commit()
    assert not model.inputs


def test_busy_account_returns_429(client: TestClient, corpus: Corpus, model: Model):
    with routes.reserve(corpus.alice):
        response = compare(client, corpus)
    assert (
        response.status_code == 429
        and response.json()["detail"]["code"] == "agent_busy"
    )
    assert not model.inputs


@pytest.mark.usefixtures("model")
def test_deleted_account_cascades_history(client: TestClient):
    session_response = client.post(
        "/api/v1/users/signup",
        json={
            "email": f"agent-cascade-{uuid4().hex}@example.com",
            "password": "test-account-only",
        },
    )
    actor = session_response.json()["id"]
    run = client.post(
        "/api/v1/agent/locate",
        headers=auth(actor),
        json={
            "query": "absent-string",
            "match_mode": "literal",
        },
    )
    assert run.status_code == 200, run.text
    record_id = run.json()["id"]
    assert client.delete("/api/v1/users/me", headers=auth(actor)).status_code == 200
    with Session(engine) as session:
        assert session.get(AgentRun, record_id) is None


def test_literal_failure_cannot_claim_exhaustive_coverage(
    client: TestClient,
    corpus: Corpus,
    monkeypatch,
    model: Model,
):
    from app.services.agent import runtime

    def broken(*_args):
        raise RuntimeError("internal scan failure")

    monkeypatch.setattr(runtime, "scan_literal", broken)
    response = client.post(
        "/api/v1/agent/locate",
        headers=auth(corpus.alice),
        json={
            "query": "Calibrated evidence",
            "match_mode": "literal",
            "scope": "custom",
            "document_ids": [str(corpus.pdf)],
        },
    )
    result = response.json()["result"]
    assert result["status"] == "failed"
    assert not result["coverage"]["exhaustive"]
    assert "internal scan failure" not in response.text and not model.inputs
