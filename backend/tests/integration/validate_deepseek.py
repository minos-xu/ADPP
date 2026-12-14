"""Preflight (no charge) or explicitly approved three-document DeepSeek acceptance."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from tests.integration.smoke_mvp import register_and_login
from tests.utils.documents import make_docx, make_pdf

ROOT = Path(__file__).resolve().parents[3]
API = "/api/v1"
HEALTH_URL = "http://127.0.0.1:8002"
STATE_CODE = """
import json
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from app.core.config import settings as s
from app.core.db import engine
with engine.connect() as db:
    identity = db.execute(text("SELECT current_database(), inet_server_addr()")).one()
    head = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
key = (s.OPENAI_API_KEY.get_secret_value() if s.OPENAI_API_KEY else "").strip().casefold()
print(json.dumps({
    "database": [identity[0], str(identity[1])],
    "alembic": head,
    "expected_head": ScriptDirectory.from_config(Config("alembic.ini")).get_current_head(),
    "storage": str(s.DOCUMENT_STORAGE_DIR),
    "provider": s.OPENAI_BASE_URL.host,
    "official_endpoint": (
        s.OPENAI_BASE_URL.scheme == "https"
        and s.OPENAI_BASE_URL.host == "api.deepseek.com"
        and s.OPENAI_BASE_URL.port in {443, None}
        and s.OPENAI_BASE_URL.path in {"/", "/v1", "/v1/", "", None}
        and not any((s.OPENAI_BASE_URL.username, s.OPENAI_BASE_URL.password,
                     s.OPENAI_BASE_URL.query, s.OPENAI_BASE_URL.fragment))
    ),
    "key_present": bool(key and not key.startswith(("your-", "your_", "mock-", "<"))
                        and key not in {"changethis", "placeholder", "none", "test"}),
    "model": s.OPENAI_MODEL if s.OPENAI_MODEL in ("deepseek-flash", "deepseek-v4-pro") else None,
    "retries": s.PROCESSING_MAX_RETRIES,
    "run_id": str(s.LLM_VALIDATION_RUN_ID),
    "budget": s.LLM_VALIDATION_MAX_REQUESTS,
    "max_output": s.LLM_MAX_OUTPUT_TOKENS,
    "non_thinking": s.DEEPSEEK_DISABLE_THINKING,
}))
"""
DB_CODE = """
import json, sys
from uuid import UUID
from sqlmodel import Session
from app.core.db import engine
from app.models import ProcessingTask
from app.document_schemas import TaskPublic
with Session(engine) as session:
    task = session.get(ProcessingTask, UUID(sys.argv[1]))
    assert task is not None
    print(json.dumps({"stored_task": TaskPublic.model_validate(task, from_attributes=True)
                      .model_dump(mode="json"), "celery_id": str(task.celery_task_id)}))
"""
LEDGER_CODE = """
import json
from app.core.config import settings
root = settings.DOCUMENT_STORAGE_DIR / ".llm-validation" / str(settings.LLM_VALIDATION_RUN_ID)
entries = []
for path in sorted(root.glob("*.jsonl")):
    events = []
    for line in path.read_text().splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            events.append({"incomplete": True})
    entries.append({"slot": path.stem, "events": events})
print(json.dumps(entries))
"""


def docker(*args: str, run_id: UUID, compose: bool = True) -> str:
    command = ["docker"]
    if compose:
        command += [
            "compose",
            "-p",
            f"adpp-deepseek-{run_id}",
            "-f",
            "compose.mvp.yml",
            "-f",
            "compose.mvp.validation.yml",
        ]
    result = subprocess.run(
        command + list(args),
        cwd=ROOT,
        env={**os.environ, "ADPP_VALIDATION_RUN_ID": str(run_id)},
        capture_output=True,
        text=True,
        timeout=25,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Docker validation check failed ({args[0]}).")
    return result.stdout


def inside(run_id: UUID, service: str, code: str, *args: str) -> Any:
    return json.loads(
        docker("exec", "-T", service, "python", "-c", code, *args, run_id=run_id)
    )


def preflight(run_id: UUID, client: httpx.Client) -> dict[str, object]:
    services = set(
        docker("ps", "--services", "--status", "running", run_id=run_id).splitlines()
    )
    if services != {"backend", "worker", "redis", "db"}:
        raise RuntimeError("Start the dedicated validation Compose stack without Mock.")
    if docker("port", "backend", "8000", run_id=run_id).strip() != "127.0.0.1:8002":
        raise RuntimeError("Validation API is not bound to the expected loopback port.")
    if client.get(API + "/utils/health-check/").json() is not True:
        raise RuntimeError("Validation API is not healthy.")
    if (
        docker("exec", "-T", "redis", "redis-cli", "ping", run_id=run_id).strip()
        != "PONG"
    ):
        raise RuntimeError("Validation Redis is not healthy.")

    ping = docker(
        "exec",
        "-T",
        "worker",
        "celery",
        "-A",
        "app.core.celery_app:celery_app",
        "inspect",
        "ping",
        "--timeout",
        "5",
        run_id=run_id,
    )
    if "pong" not in ping:
        raise RuntimeError("Validation Celery worker did not respond to Redis ping.")

    api, worker = (
        inside(run_id, service, STATE_CODE) for service in ("backend", "worker")
    )
    mounts = []
    for service in ("backend", "worker"):
        container = docker("ps", "-q", service, run_id=run_id).strip()
        volume = docker(
            "inspect",
            "--format",
            '{{range .Mounts}}{{if eq .Destination "/data/documents"}}{{.Name}}{{end}}{{end}}',
            container,
            run_id=run_id,
            compose=False,
        ).strip()
        mounts.append(volume)
    if (
        api["database"] != worker["database"]
        or api["alembic"] != worker["alembic"]
        or worker["alembic"] != worker["expected_head"]
        or api["storage"] != "/data/documents"
        or worker["storage"] != "/data/documents"
        or mounts[0] != f"adpp-deepseek-{run_id}_document-data"
        or mounts[0] != mounts[1]
    ):
        raise RuntimeError(
            "API and worker did not verify the same migrated DB and storage."
        )
    if (
        not worker["official_endpoint"]
        or worker["run_id"] != str(run_id)
        or worker["budget"] != 6
        or worker["retries"] != 1
        or worker["max_output"] != 512
        or not worker["non_thinking"]
    ):
        raise RuntimeError(
            "Worker does not have the approved endpoint and request limits."
        )
    return {
        "ready": bool(worker["key_present"] and worker["model"]),
        "model": worker["model"],
        "key_present": worker["key_present"],
        "alembic": worker["alembic"],
        "shared_storage": True,
        "same_database": True,
        "request_limit": worker["budget"],
    }


def wait_for_result(
    client: httpx.Client, headers: dict[str, str], task_id: str
) -> dict:
    deadline = time.monotonic() + 155
    while time.monotonic() < deadline:
        response = client.get(f"{API}/tasks/{task_id}", headers=headers)
        response.raise_for_status()
        task = response.json()
        if task["status"] in {"succeeded", "failed"}:
            return task
        time.sleep(0.5)
    raise RuntimeError(f"Timed out polling task {task_id}.")


def validate(run_id: UUID, *, approved: bool) -> int:
    with httpx.Client(base_url=HEALTH_URL, timeout=15, trust_env=False) as client:
        state = preflight(run_id, client)
        sys.stdout.write(json.dumps(state) + "\n")
        if not approved:
            return 0
        if not state["ready"]:
            raise RuntimeError("Worker needs a DeepSeek key and a supported model.")
        evidence = ROOT / ".tools" / "deepseek-validation" / f"{run_id}.json"
        evidence.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with evidence.open("x", encoding="utf-8") as handle:
            documents: list[dict] = []
            report = {"run_id": str(run_id), "preflight": state, "documents": documents}
            try:
                if inside(run_id, "worker", LEDGER_CODE):
                    raise RuntimeError(
                        "Use a fresh run UUID and empty validation budget."
                    )
                fixtures = (
                    (
                        "orchard.pdf",
                        make_pdf("Cedar Orchard planted 37 seedlings on Friday."),
                        "37",
                    ),
                    (
                        "invoice.docx",
                        make_docx("Pine Workshop approved 48 credits for supplies."),
                        "48",
                    ),
                    (
                        "schedule.md",
                        b"# Maple Club\nThe club scheduled 19 sessions.\n\n- Review plans\n- Book rooms\n",
                        "19",
                    ),
                )
                for name, data, fact in fixtures:
                    headers = register_and_login(client)
                    response = client.post(
                        f"{API}/documents/upload",
                        headers=headers,
                        files={"file": (name, data)},
                    )
                    response.raise_for_status()
                    submitted = response.json()
                    document = {"filename": name, **submitted, "expected_fact": fact}
                    documents.append(document)
                    task = wait_for_result(client, headers, submitted["task_id"])
                    history_response = client.get(
                        f"{API}/documents/{submitted['document_id']}/history",
                        headers=headers,
                    )
                    history_response.raise_for_status()
                    stored = inside(run_id, "backend", DB_CODE, submitted["task_id"])
                    logs = docker("logs", "--no-log-prefix", "worker", run_id=run_id)
                    document.update(
                        task=task,
                        worker_received=f"Task adpp.process_document[{stored['celery_id']}] received"
                        in logs,
                        database_matches=stored["stored_task"] == task,
                        history_matches=task in history_response.json()["data"],
                    )
                    result = task["result_json"]
                    document["fact_present"] = bool(
                        result
                        and fact in " ".join([result["summary"], *result["key_points"]])
                    )
                    if not (
                        result
                        and task["status"] == "succeeded"
                        and task["started_at"]
                        and task["completed_at"]
                        and result["llm"]
                        and result["llm"]["model"]
                        and document["worker_received"]
                        and document["database_matches"]
                        and document["history_matches"]
                        and document["fact_present"]
                    ):
                        raise RuntimeError(
                            f"{name} did not meet acceptance; see local evidence."
                        )
            finally:
                try:
                    report["requests"] = inside(run_id, "worker", LEDGER_CODE)
                except (RuntimeError, subprocess.TimeoutExpired):
                    report["request_evidence_unavailable"] = True
                json.dump(report, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                sys.stdout.write(f"Local validation evidence written to {evidence}\n")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=UUID)
    parser.add_argument("--approve-paid", action="store_true")
    options = parser.parse_args()
    try:
        sys.exit(validate(options.run_id, approved=options.approve_paid))
    except (
        RuntimeError,
        httpx.HTTPError,
        subprocess.TimeoutExpired,
        FileExistsError,
    ) as exc:
        # Never echo HTTP request details or authorization headers.
        message = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        sys.exit(f"Validation stopped: {message}")
