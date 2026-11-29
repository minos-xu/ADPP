from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import worker
from app.core.config import settings
from app.core.db import engine
from app.document_schemas import DocumentSummary
from app.models import ProcessingTask
from app.services import processing
from app.services.llm import LLMError, TransientLLMError
from tests.utils.documents import make_docx, make_pdf
from tests.utils.utils import random_email

API = "/api/v1"
SUMMARY = {
    "summary": "Council approved a budget.",
    "key_points": ["Budget approved"],
    "key_information": {"document_type": "minutes", "main_topic": "budget"},
}


@pytest.fixture
def owner_headers(client):
    return register_and_login(client)


def register_and_login(client: TestClient) -> dict[str, str]:
    email, password = random_email(), "document-tests-only"
    signed_up = client.post(
        f"{API}/users/signup", json={"email": email, "password": password}
    )
    assert signed_up.status_code == 200
    login = client.post(
        f"{API}/login/access-token", data={"username": email, "password": password}
    )
    assert login.status_code == 200
    return {"Authorization": "Bearer " + login.json()["access_token"]}


@pytest.fixture
def storage(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def published(monkeypatch):
    messages = []

    def fake_publish(task_id, celery_id, *, attempt=0, countdown=0):
        with Session(engine) as session:
            task = session.get(ProcessingTask, task_id)
            assert task is not None and task.celery_task_id == celery_id
            assert task.retry_count == attempt and task.status == "pending"
        messages.append((task_id, attempt, countdown))

    monkeypatch.setattr(processing, "publish_processing_task", fake_publish)
    monkeypatch.setattr(worker, "publish_processing_task", fake_publish)
    return messages


def upload(
    client, headers, name="council.md", data=b"# Council minutes", mime="text/plain"
):
    return client.post(
        f"{API}/documents/upload", headers=headers, files={"file": (name, data, mime)}
    )


def read_task(client, headers, task_id):
    response = client.get(f"{API}/tasks/{task_id}", headers=headers)
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("council.pdf", make_pdf("Council budget"), "application/pdf"),
        (
            "council.docx",
            make_docx("Council budget"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("council.md", b"# Council budget", "text/markdown"),
    ],
)
def test_upload_process_and_download_formats(
    client, owner_headers, storage, published, monkeypatch, name, data, expected
):
    processed = []

    def fake_model(text):
        assert "Council budget" in text
        processed.append(text)
        identifier = str(published[0][0])
        assert read_task(client, owner_headers, identifier)["status"] == "running"
        assert worker.claim_document(UUID(identifier), 0) is None
        return DocumentSummary.model_validate(SUMMARY)

    monkeypatch.setattr(worker, "summarize_document", fake_model)
    response = upload(
        client, owner_headers, f"../../{name}", data, "application/octet-stream"
    )
    assert response.status_code == 202
    document_id, task_id = response.json()["document_id"], response.json()["task_id"]
    assert read_task(client, owner_headers, task_id)["status"] == "pending"

    worker.process_document_task.run(task_id)
    worker.process_document_task.run(
        task_id
    )  # Duplicate delivery cannot overwrite results.
    task = read_task(client, owner_headers, task_id)
    assert len(processed) == 1
    assert task["status"] == "succeeded"
    assert task["started_at"] and task["completed_at"] and task["error_message"] is None
    assert task["result_json"]["summary"] == SUMMARY["summary"]
    assert not task["result_json"]["input_truncated"]
    path = f"{API}/documents/{document_id}"
    details = client.get(path, headers=owner_headers).json()
    assert details["filename"] == name and details["file_size"] == len(data)
    assert details["content_type"] == expected and details["status"] == "succeeded"
    assert "storage_key" not in details
    assert next(storage.iterdir()).name != name
    response = client.get(path + "/download", headers=owner_headers)
    assert response.status_code == 200 and response.content == data
    assert response.headers["content-disposition"].startswith("attachment;")
    assert client.delete(path, headers=owner_headers).status_code == 204
    assert list(storage.iterdir()) == []
    assert (
        client.get(f"{API}/tasks/{task_id}", headers=owner_headers).status_code == 404
    )


def test_owner_scope_pagination_and_unauthenticated(
    client, owner_headers, storage, published
):
    other = register_and_login(client)
    result = upload(client, owner_headers).json()
    second = upload(client, owner_headers, "second.md").json()
    assert len(published) == len(list(storage.iterdir())) == 2
    path = f"{API}/documents/{result['document_id']}"
    own = client.get(f"{API}/documents?offset=1&limit=1", headers=owner_headers).json()
    assert own["count"] == 2 and own["data"][0]["id"] == result["document_id"]
    assert (
        client.get(f"{API}/documents?limit=0", headers=owner_headers).status_code == 422
    )
    assert client.get(f"{API}/documents", headers=other).json() == {
        "data": [],
        "count": 0,
    }
    for method, endpoint in [
        ("GET", path),
        ("GET", path + "/download"),
        ("DELETE", path),
        ("GET", path + "/history"),
        ("POST", path + "/retry"),
        ("GET", f"{API}/tasks/{result['task_id']}"),
    ]:
        assert client.request(method, endpoint, headers=other).status_code == 404
        assert client.request(method, endpoint).status_code == 401
    assert upload(client, {}).status_code == 401
    assert (
        client.get(
            f"{API}/documents/{second['document_id']}", headers=owner_headers
        ).status_code
        == 200
    )
    assert client.post(path + "/retry", headers=owner_headers).status_code == 409


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("unknown.exe", b"abc", 415),
        ("fake.pdf", b"not a pdf", 415),
        ("fake.docx", b"not a zip", 400),
        ("fake.md", b"\xff", 415),
        ("binary.md", b"x\x00y", 415),
        ("empty.md", b"", 400),
    ],
)
def test_invalid_files_leave_no_metadata_or_storage(
    client, owner_headers, storage, published, name, data, expected
):
    assert upload(client, owner_headers, name, data).status_code == expected
    assert client.get(f"{API}/documents", headers=owner_headers).json()["count"] == 0
    assert not list(storage.iterdir()) and not published


def test_upload_size_bound(client, owner_headers, storage, published, monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 8)
    assert upload(client, owner_headers, data=b"*" * 9).status_code == 413
    assert list(storage.iterdir()) == [] and not published


@pytest.mark.parametrize(
    "name,data", [("broken.pdf", b"%PDF-1.7\nbroken"), ("blank.md", b"   ")]
)
def test_parse_failure_is_permanent(
    client, owner_headers, storage, published, monkeypatch, name, data
):
    def should_not_call(_text):
        pytest.fail("invalid documents must not reach the model")

    monkeypatch.setattr(worker, "summarize_document", should_not_call)
    submitted = upload(client, owner_headers, name, data).json()
    worker.process_document_task.run(submitted["task_id"])
    task = read_task(client, owner_headers, submitted["task_id"])
    assert task["status"] == "failed"
    assert task["error_message"] and task["retry_count"] == 0 and len(published) == 1
    assert len(list(storage.iterdir())) == 1


def test_provider_retry_and_history(
    client, owner_headers, storage, published, monkeypatch
):
    monkeypatch.setattr(settings, "PROCESSING_MAX_RETRIES", 1)

    def unavailable(_text):
        raise TransientLLMError("Model service timed out.")

    monkeypatch.setattr(worker, "summarize_document", unavailable)
    submitted = upload(client, owner_headers).json()
    task_id = submitted["task_id"]
    worker.process_document_task.run(task_id, 0)
    task = read_task(client, owner_headers, task_id)
    assert task["status"] == "pending" and task["retry_count"] == 1
    assert published[-1] == (UUID(task_id), 1, 2)
    worker.process_document_task.run(task_id, 0)
    assert read_task(client, owner_headers, task_id)["status"] == "pending"
    worker.process_document_task.run(task_id, 1)
    assert read_task(client, owner_headers, task_id)["status"] == "failed"
    assert len(published) == 2

    path = f"{API}/documents/{submitted['document_id']}"
    retry = client.post(path + "/retry", headers=owner_headers)
    assert retry.status_code == 202 and retry.json()["task_id"] != task_id
    assert client.post(path + "/retry", headers=owner_headers).status_code == 409
    monkeypatch.setattr(settings, "LLM_MAX_INPUT_CHARS", 5)
    monkeypatch.setattr(
        worker, "summarize_document", lambda _: DocumentSummary.model_validate(SUMMARY)
    )
    worker.process_document_task.run(retry.json()["task_id"])
    history = client.get(path + "/history", headers=owner_headers).json()
    assert history["count"] == 2
    assert len(list(storage.iterdir())) == 1
    assert [t["status"] for t in history["data"]] == ["succeeded", "failed"]
    assert history["data"][0]["result_json"]["input_truncated"]
    assert history["data"][0]["result_json"]["input_characters"] == 5


def test_broker_publish_failure_persists_status(
    client, owner_headers, storage, monkeypatch
):
    def broken(*_args, **_kwargs):
        raise ConnectionError("secret broker diagnostic")

    monkeypatch.setattr(processing, "publish_processing_task", broken)
    response = upload(client, owner_headers)
    assert response.status_code == 202
    result = response.json()
    assert result["status"] == "failed"
    task = read_task(client, owner_headers, result["task_id"])
    assert task["status"] == "failed" and task["completed_at"]
    assert task["error_message"] == processing.BROKER_FAILURE
    assert len(list(storage.iterdir())) == 1


def test_running_cannot_be_deleted_then_missing_file_is_404(
    client, owner_headers, storage, published, monkeypatch
):
    submitted = upload(client, owner_headers).json()
    path = f"{API}/documents/{submitted['document_id']}"

    assert published[0][0] == UUID(submitted["task_id"])

    def rejected(_text):
        assert client.delete(path, headers=owner_headers).status_code == 409
        raise LLMError("Model service rejected the request.")

    monkeypatch.setattr(worker, "summarize_document", rejected)
    worker.process_document_task.run(submitted["task_id"])
    assert (
        read_task(client, owner_headers, submitted["task_id"])["error_message"]
        == "Model service rejected the request."
    )
    next(storage.iterdir()).unlink()
    assert client.get(path + "/download", headers=owner_headers).status_code == 404
    assert client.delete(path, headers=owner_headers).status_code == 204


def test_commit_error_removes_uploaded_file(
    client, owner_headers, storage, published, monkeypatch
):
    from sqlalchemy.exc import SQLAlchemyError

    original_commit = Session.commit

    def fail_document_commit(session):
        if any(isinstance(obj, ProcessingTask) for obj in session.new):
            raise SQLAlchemyError("test commit failure")
        return original_commit(session)

    monkeypatch.setattr(Session, "commit", fail_document_commit)
    with pytest.raises(SQLAlchemyError):
        upload(client, owner_headers)
    assert list(storage.iterdir()) == [] and not published
    assert client.get(f"{API}/documents", headers=owner_headers).json()["count"] == 0
