"""Run against the opt-in Compose mock stack using real HTTP and file bytes."""

import secrets
import sys
import time
from uuid import uuid4

import httpx

from tests.utils.documents import make_docx, make_pdf

PREFIX = "/api/v1"


def register_and_login(client: httpx.Client) -> dict[str, str]:
    email = f"mvp-smoke-{uuid4().hex}@example.com"
    password = secrets.token_urlsafe(20)
    response = client.post(
        f"{PREFIX}/users/signup", json={"email": email, "password": password}
    )
    assert response.status_code == 200, "signup failed"
    response = client.post(
        f"{PREFIX}/login/access-token",
        data={"username": email, "password": password},
    )
    assert response.status_code == 200, "login failed"
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def wait_for_task(client: httpx.Client, headers: dict[str, str], task_id: str) -> dict:
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        response = client.get(f"{PREFIX}/tasks/{task_id}", headers=headers)
        assert response.status_code == 200
        task = response.json()
        if task["status"] in {"succeeded", "failed"}:
            return task
        time.sleep(0.2)
    raise AssertionError(f"Task {task_id} did not reach a terminal state")


def smoke(port: int) -> None:
    fixtures = (
        ("sample.pdf", make_pdf("PDF source text"), "PDF source text", 0),
        ("sample.docx", make_docx("DOCX source text"), "DOCX source text", 0),
        (
            "sample.md",
            f"# mock retry once {uuid4().hex}".encode(),
            "mock retry once",
            1,
        ),
        (
            "manual.md",
            f"# mock reject once {uuid4().hex}".encode(),
            "mock reject once",
            0,
        ),
    )
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False
    ) as client:
        assert client.get("/docs").status_code == 200
        assert (
            f"{PREFIX}/documents/upload"
            in client.get(f"{PREFIX}/openapi.json").json()["paths"]
        )
        owner, other = register_and_login(client), register_and_login(client)
        for filename, content, selected_text, retries in fixtures:
            result = client.post(
                f"{PREFIX}/documents/upload",
                headers=owner,
                files={"file": (filename, content)},
            )
            assert result.status_code == 202
            submitted = result.json()
            doc_path = f"{PREFIX}/documents/{submitted['document_id']}"
            task_path = f"{PREFIX}/tasks/{submitted['task_id']}"
            assert client.get(task_path, headers=other).status_code == 404
            for method, suffix in [
                ("GET", ""),
                ("GET", "/download"),
                ("GET", "/history"),
                ("DELETE", ""),
            ]:
                assert (
                    client.request(method, doc_path + suffix, headers=other).status_code
                    == 404
                )
            assert client.get(doc_path, headers=owner).json()["filename"] == filename
            assert client.get(doc_path + "/download", headers=owner).content == content

            task = wait_for_task(client, owner, submitted["task_id"])
            if filename == "manual.md":
                assert task["status"] == "failed" and task["retry_count"] == 0
                retry = client.post(doc_path + "/retry", headers=owner)
                assert retry.status_code == 202
                task = wait_for_task(client, owner, retry.json()["task_id"])
                history = client.get(doc_path + "/history", headers=owner).json()[
                    "data"
                ]
                assert [entry["status"] for entry in history] == ["succeeded", "failed"]
            assert task["status"] == "succeeded", task.get("error_message")
            assert task["retry_count"] == retries
            assert task["result_json"]["summary"].startswith("Mock summary:")
            assert selected_text in task["result_json"]["summary"]
            assert client.delete(doc_path, headers=owner).status_code == 204
            sys.stdout.write(
                f"{filename}: worker parsed, mock response stored, ownership enforced\n"
            )

        for headers in (owner, other):
            assert (
                client.delete(f"{PREFIX}/users/me", headers=headers).status_code == 200
            )


if __name__ == "__main__":
    smoke(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
