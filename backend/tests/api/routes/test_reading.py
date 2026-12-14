from io import BytesIO
from uuid import UUID

import pytest
from docx import Document as WordDocument
from pypdf import PdfWriter
from sqlmodel import Session

from app import worker
from app.core.db import engine
from app.models import Document, DocumentText, UserDocument
from app.services.backfill_reading import backfill_reading
from app.services.documents import storage_path
from app.services.llm import LLMError
from app.services.reading import store_processing_snapshot
from app.services.reading_text import extract_reading_text
from tests.api.routes.test_document_visibility import account, upload
from tests.api.routes.test_document_visibility import (
    workspace as reading_workspace,  # noqa: F401
)
from tests.utils.documents import make_pdf

API = "/api/v1"


def path(document):
    return f"{API}/documents/{document['document_id']}"


def send(client, headers, name, data):
    response = client.post(
        f"{API}/documents/upload", headers=headers, files={"file": (name, data)}
    )
    assert response.status_code == 202
    return response.json()


@pytest.mark.usefixtures("reading_workspace")
def test_reading_acl_pin_open_position_and_delete(client):
    a, a_id = account(client)
    b, b_id = account(client)
    admin, _ = account(client, admin=True)
    private = upload(client, a, body="# Orchard\n\nPrivate outline")
    public = upload(
        client, admin, body="# Archive\n\nPublic handbook", visibility="public"
    )
    worker.process_document(private["task_id"])
    worker.process_document(public["task_id"])

    for suffix, method in (
        ("/content", "GET"),
        ("/pin", "PUT"),
        ("/pin", "DELETE"),
        ("/open", "POST"),
        ("/reading-position", "PATCH"),
    ):
        response = client.request(
            method,
            path(private) + suffix,
            headers=b,
            json={"revision": "d" * 64, "segment_id": "line-1"}
            if method == "PATCH"
            else None,
        )
        assert response.status_code == 404

    for headers in (a, b):
        res = client.get(path(public) + "/content", headers=headers)
        assert res.status_code == 200
        assert res.headers["cache-control"] == "private, no-store"
        assert res.json()["segments"][0]["source_line"] == 1
        assert res.json()["page_count"] is None
        position = {
            "revision": res.json()["text_revision"],
            "segment_id": res.json()["segments"][-1]["id"],
        }
        assert client.post(path(public) + "/open", headers=headers).status_code == 200
        assert client.post(path(public) + "/open", headers=headers).status_code == 200
        saved = client.patch(
            path(public) + "/reading-position", headers=headers, json=position
        )
        assert saved.json()["last_position"]["segment_id"] == position["segment_id"]
        assert (
            client.patch(
                path(public) + "/reading-position",
                headers=headers,
                json={**position, "revision": "d" * 64},
            ).status_code
            == 409
        )

    assert client.put(path(public) + "/pin", headers=a).json()["is_pinned"]
    b_state = client.get(f"{API}/workspace/documents", headers=b).json()
    assert not b_state["pinned"] and len(b_state["recent"]) == 1
    a_state = client.get(f"{API}/workspace/documents", headers=a).json()
    assert len(a_state["pinned"]) == 1 and not a_state["recent"]
    assert not client.delete(path(public) + "/pin", headers=a).json()["is_pinned"]
    assert client.get(f"{API}/workspace/documents", headers=a).json()["recent"][0][
        "state"
    ]["last_position"]
    document_id = UUID(public["document_id"])
    with Session(engine) as session:
        assert session.get(UserDocument, (a_id, document_id))
        assert session.get(UserDocument, (b_id, document_id))
    assert client.delete(f"{API}/users/me", headers=b).status_code == 200
    with Session(engine) as session:
        assert session.get(UserDocument, (b_id, document_id)) is None
    assert client.delete(path(public), headers=admin).status_code == 204
    with Session(engine) as session:
        assert session.get(UserDocument, (a_id, document_id)) is None
        assert session.get(DocumentText, document_id) is None
    assert client.get(path(public) + "/content", headers=a).status_code == 404


@pytest.mark.usefixtures("reading_workspace")
def test_pdf_pages_and_snapshot_survive_summary_failure(client, tmp_path, monkeypatch):
    a, _ = account(client)
    document = send(client, a, "research.pdf", make_pdf("Actual PDF research page"))
    assert (
        client.get(path(document) + "/content", headers=a).json()["status"] == "pending"
    )

    def broken(_text):
        raise LLMError("model failure")

    monkeypatch.setattr(worker, "summarize_document", broken)
    worker.process_document(document["task_id"])
    assert client.get(path(document), headers=a).json()["status"] == "failed"
    reading = client.get(path(document) + "/content", headers=a).json()
    assert reading["status"] == "ready"
    assert reading["page_count"] == 1 and reading["segments"][0]["page"] == 1
    assert "Actual PDF research page" in reading["segments"][0]["text"]
    position = {"revision": reading["text_revision"], "page": 1}
    assert (
        client.patch(
            path(document) + "/reading-position", headers=a, json=position
        ).status_code
        == 200
    )
    assert (
        client.patch(
            path(document) + "/reading-position",
            headers=a,
            json={**position, "page": 2},
        ).status_code
        == 422
    )
    assert not store_processing_snapshot(
        UUID(document["task_id"]),
        99,
        extract_reading_text(tmp_path / "missing.pdf", "application/pdf"),
    )


@pytest.mark.usefixtures("reading_workspace")
def test_docx_markdown_empty_corrupt_and_scanned(client):
    a, _ = account(client)
    docx = WordDocument()
    docx.add_heading("Reading notes", level=1)
    docx.add_paragraph("Evidence from the experiment.")
    table = docx.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Method"
    table.cell(0, 1).text = "Baseline"
    file = BytesIO()
    docx.save(file)
    word = send(client, a, "report.docx", file.getvalue())
    worker.process_document(word["task_id"])
    first = client.get(path(word) + "/content", headers=a, params={"limit": 2}).json()
    assert [segment["kind"] for segment in first["segments"]] == [
        "heading",
        "paragraph",
    ]
    assert first["segments"][1]["paragraph"] == 2
    assert first["page_count"] is None and first["next_offset"] == 2
    second = client.get(
        path(word) + "/content",
        headers=a,
        params={"offset": 2, "revision": first["text_revision"]},
    ).json()
    assert second["segments"][0]["cells"] == ["Method", "Baseline"]
    assert second["segments"][0]["table"] == 1
    md = send(
        client,
        a,
        "archive.md",
        b"# Overview\r\n\r\n| A | B |\r\n| - | - |\r\n| a | b |\r\n",
    )
    worker.process_document(md["task_id"])
    markdown = client.get(path(md) + "/content", headers=a).json()
    assert markdown["segments"][1]["source_line"] == 3
    assert markdown["segments"][1]["source_end_line"] == 5
    assert "| a | b |" in markdown["segments"][1]["text"]
    assert markdown["page_count"] is None
    assert (
        client.get(
            path(md) + "/content", headers=a, params={"revision": "d" * 64}
        ).status_code
        == 409
    )

    scan = PdfWriter()
    scan.add_blank_page(width=300, height=400)
    scan.add_blank_page(width=300, height=400)
    scan.write(file := BytesIO())
    for name, body, state, page_count in (
        ("empty.md", b"   ", "empty", None),
        ("bad.pdf", b"%PDF-1.4\ncorrupt", "failed", None),
        ("scanned.pdf", file.getvalue(), "empty", 2),
    ):
        record = send(client, a, name, body)
        worker.process_document(record["task_id"])
        content = client.get(path(record) + "/content", headers=a).json()
        assert content["status"] == state and content["page_count"] == page_count


@pytest.mark.usefixtures("reading_workspace")
def test_historical_backfill_revision_and_work_attempt(client, monkeypatch):
    a, _ = account(client)
    document = send(client, a, "large.md", b"x" * 9_000)
    identifier = UUID(document["document_id"])
    with Session(engine) as session:
        stored = session.get(Document, identifier)
        stored.status = "succeeded"
        session.add(stored)
        key = stored.storage_key
        session.commit()
    assert (
        client.get(path(document) + "/content", headers=a).json()["status"]
        == "unavailable"
    )
    assert backfill_reading(1, identifier) == 1
    assert backfill_reading(1, identifier) == 0
    content = client.get(path(document) + "/content", headers=a).json()
    assert content["truncated"] and len(content["segments"][0]["text"]) == 8_000
    task_id = UUID(document["task_id"])
    assert worker.claim_document(task_id, 0) is not None
    monkeypatch.setattr(worker, "publish_processing_task", lambda *args, **kwargs: None)
    worker._schedule_retry(
        task_id, worker.WorkInput(key, "text/markdown", UUID(int=1)), 0, "temporary"
    )
    assert worker.claim_document(task_id, 1) is not None
    candidate = extract_reading_text(storage_path(key), "text/markdown")
    assert store_processing_snapshot(task_id, 1, candidate)
    assert not store_processing_snapshot(task_id, 0, candidate)
    assert (
        client.get(path(document) + "/content", headers=a).json()["text_revision"]
        == content["text_revision"]
    )
