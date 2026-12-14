from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import worker
from app.core.db import engine
from app.models import (
    Document,
    DocumentChunk,
    DocumentNote,
    DocumentText,
    DocumentVisibility,
)
from app.services.rag import rag_service
from app.services.rag.schemas import AnswerDraft
from tests.api.routes.test_document_visibility import account, upload
from tests.api.routes.test_document_visibility import (
    workspace as notes_workspace,  # noqa: F401
)
from tests.utils.documents import make_docx, make_pdf


@pytest.mark.usefixtures("notes_workspace")
def test_private_notes_on_a_shared_document(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, _ = account(client, admin=True)
    alice, _ = account(client)
    bob, _ = account(client)
    private = upload(client, alice, body="Private document")
    private_url = f"/api/v1/documents/{private['document_id']}"
    assert client.get(private_url + "/notes", headers=bob).status_code == 404
    target = upload(client, admin, body="# 🧪甲\n\n段落乙", visibility="public")
    worker.process_document(target["task_id"])
    document_id = UUID(target["document_id"])
    document_url = f"/api/v1/documents/{document_id}"
    payload = client.get(document_url + "/content", headers=alice).json()
    revision = payload["text_revision"]
    segment = payload["segments"][0]
    draft = {
        "text_revision": revision,
        "segment_id": segment["id"],
        "start": 2,
        "end": 4,
        "quote": "🧪甲",
    }
    content = client.get(
        document_url + "/content",
        headers=alice,
        params={"segment_id": segment["id"], "revision": revision},
    ).json()
    assert [entry["id"] for entry in content["segments"]] == [segment["id"]]
    assert content["next_offset"] is None
    with Session(engine) as session:
        chunks = session.exec(
            select(DocumentChunk).where(DocumentChunk.document_id == document_id)
        ).all()
        assert chunks
        assert {chunk.text_revision for chunk in chunks} == {revision}
        assert {chunk.segment_id for chunk in chunks} == {
            entry["id"] for entry in payload["segments"]
        }

    def write(headers: dict[str, str], content: str) -> dict:
        response = client.post(
            document_url + "/notes",
            headers=headers,
            json={"anchor": draft, "note_content": content},
        )
        assert response.status_code == 201, response.text
        assert response.headers["cache-control"] == "private, no-store"
        return response.json()

    alice_note = write(alice, "alice private")
    bob_note = write(bob, "bob private")
    captured_sources: list[dict[str, object]] = []

    def mock_answer(_system, data, _schema):
        captured_sources.extend(data["sources"])
        return AnswerDraft(answer="Evidence [1]", citations=[1]), None

    monkeypatch.setattr(rag_service, "complete_json", mock_answer)
    rag = client.post(
        "/api/v1/rag/query",
        headers=alice,
        json={"question": "段落", "document_ids": [str(document_id)]},
    )
    assert rag.status_code == 200, rag.text
    assert rag.json()["sources"]
    assert captured_sources
    assert {source["text"] for source in captured_sources} <= {
        chunk.content for chunk in chunks
    }
    forbidden = ("alice private", "bob private")
    assert all(
        text not in repr(captured_sources) and text not in rag.text
        for text in forbidden
    )

    assert alice_note["selected_text"] == "🧪甲"
    assert alice_note["anchor"]["position"]["source_line"] == 1
    alice_url = document_url + "/notes/" + alice_note["id"]
    bob_notes = client.get(document_url + "/notes", headers=bob).json()
    assert [item["id"] for item in bob_notes["data"]] == [bob_note["id"]]
    assert client.get(document_url + "/notes", headers=admin).json()["count"] == 0
    for headers in (bob, admin):
        assert client.get(alice_url, headers=headers).status_code == 404
        assert client.delete(alice_url, headers=headers).status_code == 404
        forbidden = client.patch(
            alice_url,
            headers=headers,
            json={
                "expected_updated_at": alice_note["updated_at"],
                "note_content": "replacement",
            },
        )
        assert forbidden.status_code == 404

    changes = {
        "expected_updated_at": alice_note["updated_at"],
        "note_content": "updated",
    }
    assert (
        client.patch(alice_url, headers=alice, json=changes).json()["note_content"]
        == "updated"
    )
    conflict = client.patch(alice_url, headers=alice, json=changes)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "note_conflict"
    assert client.get(alice_url, headers=alice).json()["note_content"] == "updated"
    latest = client.get(alice_url, headers=alice).json()
    ready = Barrier(2, timeout=5)

    def concurrent_edit(content):
        ready.wait()
        return client.patch(
            alice_url,
            headers=alice,
            json={"expected_updated_at": latest["updated_at"], "note_content": content},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(concurrent_edit, ("first editor", "second editor")))
    assert sorted(response.status_code for response in responses) == [200, 409]
    accepted = next(
        response.json() for response in responses if response.status_code == 200
    )
    assert (
        client.get(alice_url, headers=alice).json()["note_content"]
        == accepted["note_content"]
    )

    with Session(engine) as session:
        doc = session.get(Document, document_id)
        assert doc is not None
        doc.visibility = DocumentVisibility.PRIVATE.value
        session.commit()
    assert client.get(document_url + "/notes", headers=alice).status_code == 404
    assert client.get(alice_url, headers=alice).status_code == 404
    assert client.patch(alice_url, headers=alice, json=changes).status_code == 404
    assert client.delete(alice_url, headers=alice).status_code == 404
    denied_location = client.post(
        document_url + "/locations/resolve", headers=alice, json=draft
    )
    assert denied_location.status_code == 404
    with Session(engine) as session:
        doc = session.get(Document, document_id)
        assert doc is not None
        doc.visibility = DocumentVisibility.PUBLIC.value
        session.commit()

    with Session(engine) as session:
        reading = session.get(DocumentText, document_id)
        assert reading is not None
        reading.text_revision = "a" * 64 if revision != "a" * 64 else "b" * 64
        session.commit()
    old = client.get(alice_url, headers=alice)
    assert old.status_code == 200
    assert old.json()["selected_text"] == "🧪甲"
    assert old.json()["anchor"]["resolution"] == "stale"
    assert old.json()["anchor"]["position"] is None
    with Session(engine) as session:
        reading = session.get(DocumentText, document_id)
        assert reading is not None
        reading.text_revision = revision
        session.commit()

    obsolete = write(alice, "temporary note")
    obsolete_url = document_url + "/notes/" + obsolete["id"]
    deleted = client.delete(obsolete_url, headers=alice)
    assert deleted.status_code == 204 and deleted.content == b""
    assert deleted.headers["cache-control"] == "private, no-store"
    assert client.get(obsolete_url, headers=alice).status_code == 404

    assert client.delete("/api/v1/users/me", headers=bob).status_code == 200
    with Session(engine) as session:
        assert session.get(DocumentNote, UUID(bob_note["id"])) is None
    assert client.delete(document_url, headers=admin).status_code == 204
    with Session(engine) as session:
        assert session.get(DocumentNote, UUID(alice_note["id"])) is None


@pytest.mark.usefixtures("notes_workspace")
@pytest.mark.parametrize(
    ("kind", "filename", "payload"),
    [
        ("page", "fixture.pdf", make_pdf("A unique note sentence")),
        ("paragraph", "fixture.docx", make_docx("A unique note sentence")),
        ("markdown", "fixture.md", b"A unique note sentence"),
    ],
    ids=("pdf", "docx", "markdown"),
)
def test_note_formats_and_revision_guard(
    client: TestClient, kind: str, filename: str, payload: bytes
) -> None:
    headers, _ = account(client)
    uploaded = client.post(
        "/api/v1/documents/upload", headers=headers, files={"file": (filename, payload)}
    )
    assert uploaded.status_code == 202
    worker.process_document(uploaded.json()["task_id"])
    url = f"/api/v1/documents/{uploaded.json()['document_id']}"
    body = client.get(url + "/content", headers=headers).json()
    segment = body["segments"][0]
    assert segment["kind"] == kind
    quote = "A unique note sentence"
    assert segment["text"].startswith(quote)
    draft = {
        "text_revision": body["text_revision"],
        "segment_id": segment["id"],
        "quote": quote,
        "start": 0,
        "end": len(quote),
    }

    def save(anchor: dict) -> int:
        return client.post(
            url + "/notes",
            headers=headers,
            json={"anchor": anchor, "note_content": "Private note from the reader"},
        ).status_code

    stale = "0" * 64 if body["text_revision"] != "0" * 64 else "a" * 64
    assert save({**draft, "text_revision": stale}) == 409
    assert save({**draft, "segment_id": "page-9999"}) == 422
    assert save(draft) == 201
    reopened = client.get(url + "/notes", headers=headers).json()
    assert reopened["count"] == 1
    assert reopened["data"][0]["anchor"]["resolution"] == "exact"
    assert reopened["data"][0]["anchor"]["position"]["kind"] == kind
