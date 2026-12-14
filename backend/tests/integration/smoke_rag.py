"""Run against the dedicated adpp-rag-mock Compose stack only."""

import subprocess
import sys
import time
from pathlib import Path

import httpx

from tests.integration.smoke_mvp import register_and_login, wait_for_task
from tests.utils.documents import make_docx, make_pdf

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = [
    "docker",
    "compose",
    "-p",
    "adpp-rag-mock",
    "-f",
    "compose.mvp.yml",
    "-f",
    "compose.mvp.mock.yml",
    "-f",
    "compose.mvp.rag.mock.yml",
]
API = "/api/v1"


def main() -> None:
    with httpx.Client(
        base_url="http://127.0.0.1:8003", trust_env=False, timeout=15
    ) as client:
        owner = register_and_login(client)
        other = register_and_login(client)
        documents = []
        for name, body in [
            ("orchard.pdf", make_pdf("Orchard planted 37 trees.")),
            ("orchard.docx", make_docx("Orchard budget includes 48 shrubs.")),
            ("orchard.md", b"# Orchard\n\nPlanted 19 pears."),
        ]:
            uploaded = client.post(
                f"{API}/documents/upload", headers=owner, files={"file": (name, body)}
            )
            assert uploaded.status_code == 202
            payload = uploaded.json()
            identifier = payload["document_id"]
            documents.append(identifier)
            task = wait_for_task(client, owner, payload["task_id"])
            assert task["status"] == "succeeded" and task["result_json"]["summary"]
            document = client.get(f"{API}/documents/{identifier}", headers=owner).json()
            assert document["rag_index_status"] == "ready"
            scope = {"question": "orchard", "document_ids": [identifier]}
            response = client.post(f"{API}/rag/query", headers=owner, json=scope)
            assert response.status_code == 200
            source = response.json()["sources"][0]
            assert source["document_id"] == identifier and source["filename"] == name
            assert "orchard" in source["excerpt"].lower()
            assert (
                client.post(f"{API}/rag/query", headers=other, json=scope).status_code
                == 404
            )
            sys.stdout.write(
                f"{name}: real worker, persisted chunks, scoped citation and 404 for another user\n"
            )

        subprocess.run(COMPOSE + ["restart", "backend", "worker"], cwd=ROOT, check=True)
        for _ in range(40):
            try:
                health = client.get(f"{API}/utils/health-check/")
                if health.status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError("API did not return after restart")

        reply = client.post(
            f"{API}/rag/query", headers=owner, json={"question": "orchard", "top_k": 3}
        )
        assert {x["document_id"] for x in reply.json()["sources"]}.issubset(
            set(documents)
        )
        assert reply.json()["sources"]
        for identifier in documents:
            assert (
                client.delete(
                    f"{API}/documents/{identifier}", headers=owner
                ).status_code
                == 204
            )
        empty = client.post(
            f"{API}/rag/query", headers=owner, json={"question": "orchard"}
        )
        assert empty.status_code == 200 and empty.json()["sources"] == []
        for auth in (owner, other):
            assert client.delete(f"{API}/users/me", headers=auth).status_code == 200
        sys.stdout.write("Restart persistence and deletion sync verified\n")


if __name__ == "__main__":
    main()
