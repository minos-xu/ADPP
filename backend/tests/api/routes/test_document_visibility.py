from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Event
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func
from sqlmodel import Session, select

from app import crud, worker
from app.core.config import settings
from app.core.db import engine
from app.document_schemas import DocumentSummary
from app.models import (
    Document,
    DocumentChunk,
    DocumentVisibility,
    ProcessingStatus,
    ProcessingTask,
    User,
    UserCreate,
)
from app.services import processing
from app.services.document_access import DocumentScope
from app.services.documents import DocumentError
from app.services.rag import rag_service
from app.services.rag.embedding import EmbeddingService
from app.services.rag.reindex import reindex_document
from app.services.rag.retrieval import RetrievalService
from app.services.rag.schemas import AnswerDraft

API = "/api/v1"
PASSWORD = "adpp-visibility-tests-only"


def account(client, *, admin=False, active=True):
    email = f"{uuid4().hex}@example.com"
    with Session(engine) as session:
        user = crud.create_user(
            session=session,
            user_create=UserCreate(email=email, password=PASSWORD, is_superuser=admin),
        )
        user_id = user.id
    login = client.post(
        f"{API}/login/access-token", data={"username": email, "password": PASSWORD}
    )
    assert login.status_code == 200
    if not active:
        with Session(engine) as session:
            user = session.get(User, user_id)
            user.is_active = False
            session.commit()
    return {"Authorization": f"Bearer {login.json()['access_token']}"}, user_id


@pytest.fixture
def workspace(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path)
    monkeypatch.setattr(settings, "RAG_EMBEDDING_BACKEND", "api")
    monkeypatch.setattr(settings, "RAG_EMBEDDING_DIMENSION", 2)
    monkeypatch.setattr(settings, "LLM_VALIDATION_RUN_ID", None)
    monkeypatch.setattr(
        processing, "publish_processing_task", lambda *args, **kwargs: None
    )

    def encode(_service, texts):
        return [
            [1, 0] if text == "orchard" or "PRIVATE-B" in text else [0.8, 0.6]
            for text in texts
        ]

    def summarize(text):
        return DocumentSummary(
            summary=text,
            key_points=["test"],
            key_information={"document_type": "test", "main_topic": "orchard"},
        )

    monkeypatch.setattr(EmbeddingService, "_encode_batch", encode)
    monkeypatch.setattr(worker, "summarize_document", summarize)
    return tmp_path


def submit(client, auth, *, name="sample.md", body="orchard record", visibility=None):
    return client.post(
        f"{API}/documents/upload",
        headers=auth,
        files={"file": (name, body.encode())},
        data={} if visibility is None else {"visibility": visibility},
    )


def upload(client, auth, **kwargs):
    response = submit(client, auth, **kwargs)
    assert response.status_code == 202, response.text
    return response.json()


def db_counts():
    with Session(engine) as session:
        return (
            session.exec(select(func.count()).select_from(Document)).one(),
            session.exec(select(func.count()).select_from(ProcessingTask)).one(),
        )


def test_public_and_private_permissions(client, workspace):
    a, a_id = account(client)
    b, _ = account(client)
    admin, _ = account(client, admin=True)
    admin2, _ = account(client, admin=True)
    inactive, _ = account(client, active=False)
    tag = uuid4().hex
    a_doc = upload(client, a, name=f"{tag}_a.md")
    b_doc = upload(client, b, name=f"{tag}_b.md")
    public = upload(client, admin, name=f"{tag}_public.md", visibility="public")
    public_path = f"{API}/documents/{public['document_id']}"
    private_path = f"{API}/documents/{b_doc['document_id']}"
    a_path = f"{API}/documents/{a_doc['document_id']}"

    counts = db_counts()
    files = set(workspace.iterdir())
    assert submit(client, a, visibility="public").status_code == 403
    assert submit(client, admin, visibility="invalid").status_code == 422
    with Session(engine) as session, pytest.raises(DocumentError) as denied:
        processing.create_document(
            session,
            a_id,
            BytesIO(b"source"),
            "direct.md",
            visibility=DocumentVisibility.PUBLIC,
        )
    assert denied.value.status_code == 403
    assert db_counts() == counts
    assert set(workspace.iterdir()) == files

    assert client.get(a_path, headers=a).json()["visibility"] == "private"
    assert client.get(a_path + "/download", headers=a).status_code == 200
    assert client.get(public_path, headers=a).json()["visibility"] == "public"
    for authenticated in (a, b, admin2):
        assert client.get(public_path, headers=authenticated).status_code == 200
        assert (
            client.get(public_path + "/download", headers=authenticated).content
            == b"orchard record"
        )
    for headers, status in (({}, 401), (inactive, 400)):
        assert client.get(public_path, headers=headers).status_code == status
        assert (
            client.get(
                f"{API}/documents", headers=headers, params={"scope": "all"}
            ).status_code
            == status
        )
        assert (
            client.get(f"{API}/tasks/{public['task_id']}", headers=headers).status_code
            == status
        )
    for headers in (a, admin):
        for suffix in ("", "/download", "/history"):
            assert client.get(private_path + suffix, headers=headers).status_code == 404
        assert client.delete(private_path, headers=headers).status_code == 404
        assert client.post(private_path + "/retry", headers=headers).status_code == 404
        assert (
            client.get(f"{API}/tasks/{b_doc['task_id']}", headers=headers).status_code
            == 404
        )

    for scope, expected in (
        (None, {a_doc["document_id"]}),
        ("private", {a_doc["document_id"]}),
        ("public", {public["document_id"]}),
        ("all", {a_doc["document_id"], public["document_id"]}),
    ):
        params = {"q": f"{tag}_"}
        if scope is not None:
            params["scope"] = scope
        response = client.get(f"{API}/documents", headers=a, params=params)
        assert response.status_code == 200
        page = response.json()
        assert page["count"] == len(expected)
        assert {row["id"] for row in page["data"]} == expected
        second = client.get(
            f"{API}/documents", headers=a, params={**params, "offset": 1, "limit": 1}
        ).json()
        assert second["count"] == len(expected)
        assert len(second["data"]) == max(0, len(expected) - 1)

    assert client.delete(public_path, headers=a).status_code == 403
    assert client.post(public_path + "/retry", headers=a).status_code == 403
    with pytest.raises(DocumentError) as denied:
        reindex_document(UUID(public["document_id"]), a_id)
    assert denied.value.status_code == 403
    assert client.delete(a_path, headers=a).status_code == 204


@pytest.mark.usefixtures("workspace")
def test_public_tasks_and_admin_maintenance(client):
    a, a_id = account(client)
    admin, _ = account(client, admin=True)
    admin2, admin2_id = account(client, admin=True)
    public = upload(client, admin, visibility="public")
    doc_id = UUID(public["document_id"])
    task_id = UUID(public["task_id"])
    doc_path = f"{API}/documents/{doc_id}"
    task_path = f"{API}/tasks/{task_id}"
    assert worker.claim_document(task_id, 0) is not None
    worker._finish(
        task_id, 0, ProcessingStatus.FAILED, error="provider diagnostic /opaque/file"
    )
    with Session(engine) as session:
        document = session.get(Document, doc_id)
        document.rag_index_error = "provider diagnostic /opaque/index"
        session.add(document)
        session.commit()

    for headers in (a, admin2):
        detail = client.get(task_path, headers=headers)
        history = client.get(doc_path + "/history", headers=headers)
        assert detail.status_code == history.status_code == 200
        assert detail.json()["status"] == "failed"
        assert history.json()["data"][0] == detail.json()
        assert "/opaque/" not in detail.text
        assert "/opaque/" not in client.get(doc_path, headers=headers).text

    retry = client.post(doc_path + "/retry", headers=admin2)
    assert retry.status_code == 202
    assert retry.json()["task_id"] != str(task_id)
    worker.process_document(retry.json()["task_id"])
    new_task_path = f"{API}/tasks/{retry.json()['task_id']}"
    public_task = client.get(new_task_path, headers=a).json()
    assert public_task["status"] == "succeeded" and public_task["result_json"] is None
    assert client.get(new_task_path, headers=admin2).json()["result_json"]["summary"]
    with pytest.raises(DocumentError) as denied:
        reindex_document(doc_id, a_id)
    assert denied.value.status_code == 403
    assert reindex_document(doc_id, admin2_id) == 1
    assert client.delete(doc_path, headers=admin2).status_code == 204


@pytest.mark.usefixtures("workspace")
def test_rag_scope_filters_before_top_k_and_model(client, monkeypatch):
    a, a_id = account(client)
    b, _ = account(client)
    admin, _ = account(client, admin=True)
    own = upload(client, a, body="orchard A")
    foreign = upload(client, b, body="orchard PRIVATE-B")
    public = upload(client, admin, body="orchard public", visibility="public")
    for record in (own, foreign, public):
        worker.process_document(record["task_id"])

    calls = []

    def answer(_prompt, data, _schema):
        calls.append(data["sources"])
        return AnswerDraft(answer="Evidence [1]", citations=[1]), None

    monkeypatch.setattr(rag_service, "complete_json", answer)
    expected = {own["document_id"], public["document_id"]}
    with Session(engine) as session:
        candidates = RetrievalService(EmbeddingService()).search(
            session, a_id, "orchard", None, 1, scope=DocumentScope.ALL
        )
        assert len(candidates) == 1
        assert str(candidates[0].document_id) in expected
        assert candidates[0].retrieval_score == pytest.approx(0.8)

    def ask(**params):
        return client.post(
            f"{API}/rag/query", headers=a, json={"question": "orchard", **params}
        )

    for params, text_set in (
        ({}, {"orchard A"}),
        ({"scope": "all"}, {"orchard A", "orchard public"}),
        ({"scope": "public"}, {"orchard public"}),
        ({"document_ids": [public["document_id"]]}, {"orchard public"}),
        ({"scope": "all", "document_ids": [own["document_id"]]}, {"orchard A"}),
    ):
        response = ask(**params)
        assert response.status_code == 200, response.text
        assert {source["text"] for source in calls[-1]} == text_set
        assert {row["document_id"] for row in response.json()["sources"]} <= expected

    count = len(calls)
    for params, expected_status in (
        (
            {
                "scope": "all",
                "document_ids": [public["document_id"], foreign["document_id"]],
            },
            404,
        ),
        ({"scope": "private", "document_ids": [public["document_id"]]}, 404),
        ({"scope": "public", "document_ids": [own["document_id"]]}, 404),
        ({"scope": "all", "document_ids": []}, 422),
        ({"scope": "invalid"}, 422),
    ):
        assert ask(**params).status_code == expected_status
    assert len(calls) == count


@pytest.mark.usefixtures("workspace")
def test_rag_revalidates_documents_after_generation(client, monkeypatch):
    a, _ = account(client)
    admin, admin_id = account(client, admin=True)
    public = upload(client, admin, visibility="public")
    worker.process_document(public["task_id"])
    doc_id = UUID(public["document_id"])

    def answer(_prompt, _data, _schema):
        with Session(engine) as session:
            processing.delete_document(session, admin_id, doc_id)
        return AnswerDraft(answer="Evidence [1]", citations=[1]), None

    monkeypatch.setattr(rag_service, "complete_json", answer)
    response = client.post(
        f"{API}/rag/query",
        headers=a,
        json={"question": "orchard", "document_ids": [str(doc_id)]},
    )
    assert response.status_code == 404
    assert "sources" not in response.json()


def test_account_deletion_preserves_public_and_protects_running(client, workspace):
    a, a_id = account(client)
    admin, admin_id = account(client, admin=True)
    admin2, _ = account(client, admin=True)
    public = upload(client, admin, visibility="public")
    private = upload(client, a)
    worker.process_document(private["task_id"])
    private_id = UUID(private["document_id"])
    assert client.delete(f"{API}/users/{admin_id}", headers=admin2).status_code == 409
    assert client.delete(f"{API}/users/me", headers=admin).status_code == 409

    running = upload(client, a)
    running_task_id = UUID(running["task_id"])
    assert worker.claim_document(running_task_id, 0) is not None
    assert client.delete(f"{API}/users/me", headers=a).status_code == 409
    assert client.delete(f"{API}/users/{a_id}", headers=admin2).status_code == 409

    with Session(engine) as session:
        document = session.get(Document, private_id)
        assert (workspace / document.storage_key).is_file()
        assert session.exec(
            select(DocumentChunk).where(DocumentChunk.document_id == private_id)
        ).first()

    worker._finish(running_task_id, 0, ProcessingStatus.FAILED, error="test finish")
    assert client.delete(f"{API}/users/me", headers=a).status_code == 200
    with Session(engine) as session:
        assert session.get(User, a_id) is None
        assert session.get(Document, private_id) is None
        assert session.get(ProcessingTask, UUID(private["task_id"])) is None
        assert session.get(ProcessingTask, running_task_id) is None
        assert (
            session.exec(
                select(DocumentChunk).where(DocumentChunk.document_id == private_id)
            ).first()
            is None
        )
    assert len(list(workspace.iterdir())) == 1
    assert (
        client.get(
            f"{API}/documents/{public['document_id']}", headers=admin2
        ).status_code
        == 200
    )


@pytest.mark.parametrize("upload_committed", [False, True])
def test_account_deletion_races_upload(
    client, workspace, monkeypatch, upload_committed
):
    a, a_id = account(client)
    paused = Event()
    proceed = Event()

    def pause():
        paused.set()
        assert proceed.wait(10)

    if upload_committed:
        monkeypatch.setattr(
            processing, "publish_processing_task", lambda *args: pause()
        )
    else:
        real_save = processing.save_upload

        def save(*args):
            uploaded = real_save(*args)
            pause()
            return uploaded

        monkeypatch.setattr(processing, "save_upload", save)

    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(submit, client, a)
        try:
            assert paused.wait(10)
            assert len(list(workspace.iterdir())) == 1
            assert client.delete(f"{API}/users/me", headers=a).status_code == 200
        finally:
            proceed.set()
        response = pending.result(timeout=10)

    assert response.status_code == (202 if upload_committed else 404)
    if upload_committed:
        # A delayed delivery for the already deleted task cannot claim a document.
        submitted = response.json()
        assert worker.claim_document(UUID(submitted["task_id"]), 0) is None
        with Session(engine) as session:
            assert session.get(ProcessingTask, UUID(submitted["task_id"])) is None
    assert list(workspace.iterdir()) == []
    with Session(engine) as session:
        assert session.get(User, a_id) is None
        assert (
            session.exec(select(Document.id).where(Document.owner_id == a_id)).first()
            is None
        )
