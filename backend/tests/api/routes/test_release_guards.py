"""Defensive admission and spend checks against the isolated Redis broker."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.api.routes.login import client_address
from app.core.config import settings
from app.document_schemas import ModelUsage
from app.services import release_policy as policy

PAYLOAD = {
    "messages": [{"role": "user", "content": "synthetic sample"}],
    "max_tokens": 20,
}


@pytest.fixture
def guards(monkeypatch):
    namespace = "adpp:release-tests:" + uuid4().hex
    monkeypatch.setattr(settings, "GUARD_NAMESPACE", namespace)
    monkeypatch.setattr(settings, "RELEASE_GUARDS_ENABLED", True)
    monkeypatch.setattr(settings, "MODEL_BUDGET_PERIOD", "run")
    redis_url = settings.REDIS_URL
    yield namespace
    client = policy.redis_client(redis_url)
    keys = list(client.scan_iter(namespace + ":*"))
    if keys:
        client.delete(*keys)


def test_atomic_rate_counts_only_admitted_requests(guards):
    def ask(_index):
        try:
            policy.check_rate("login", "synthetic@example.com", (3, 60))
        except policy.PolicyDenied:
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(ask, range(12))) == 3
    keys = list(policy.redis_client(settings.REDIS_URL).scan_iter(guards + ":rate:*"))
    assert all(b"synthetic@example.com" not in key for key in keys)


def test_lease_blocks_another_process_and_releases(guards, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_GLOBAL_CONCURRENT", 1)
    actor = uuid4()
    lease = policy.acquire_agent(actor)
    source = (
        "from uuid import uuid4; from app.services.release_policy import acquire_agent, PolicyDenied; "
        "result='unexpected';\ntry: acquire_agent(uuid4())\n"
        "except PolicyDenied as exc: result=exc.code\nprint(result)"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-c", source],
            capture_output=True,
            check=True,
            text=True,
            env={
                **os.environ,
                "GUARD_NAMESPACE": guards,
                "RELEASE_GUARDS_ENABLED": "true",
                "AGENT_GLOBAL_CONCURRENT": "1",
            },
        )
        assert result.stdout.strip() == "agent_busy"
        with pytest.raises(policy.PolicyDenied, match="agent_busy"):
            policy.acquire_agent(actor)
    finally:
        policy.release_agent(lease)
    policy.release_agent(policy.acquire_agent(uuid4()))


def test_unified_worker_agent_budget_and_idempotent_settlement(guards, monkeypatch):
    monkeypatch.setattr(settings, "MODEL_GLOBAL_REQUESTS", 2)
    actor = uuid4()
    reservation = policy.reserve_model(actor, "agent:plan", PAYLOAD)
    assert reservation is not None
    reservation.usage = ModelUsage(
        prompt_tokens=7, completion_tokens=3, total_tokens=10
    )
    reservation.finish("completed")
    reservation.finish("completed")
    second = policy.reserve_model(actor, "document:summary", PAYLOAD, uuid4())
    assert second is not None
    second.finish("failed")
    with pytest.raises(policy.PolicyDenied, match="model_budget_exhausted"):
        policy.reserve_model(uuid4(), "agent:plan", PAYLOAD)
    redis = policy.redis_client(settings.REDIS_URL)
    assert redis.get(guards + ":model:run:count") == b"2"
    events = redis.xrange(guards + ":model:ledger")
    assert [row[b"state"] for _, row in events] == [
        b"reserved",
        b"completed",
        b"reserved",
        b"failed",
    ]
    assert events[-1][1][b"total_tokens"] == b"-1"
    assert all(b"synthetic sample" not in str(row).encode() for _, row in events)


@pytest.mark.usefixtures("guards")
def test_atomic_model_requests_never_overbook(monkeypatch):
    monkeypatch.setattr(settings, "MODEL_GLOBAL_REQUESTS", 2)

    def ask(_):
        try:
            return (
                policy.reserve_model(uuid4(), "document:summary", PAYLOAD) is not None
            )
        except policy.PolicyDenied:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(ask, range(8))) == 2


@pytest.mark.usefixtures("guards")
def test_redis_unavailable_blocks_paid_entry(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
    response = client.post(
        "/api/v1/login/access-token",
        data={"username": "a@example.com", "password": "any"},
    )
    assert response.status_code == 503
    assert response.json() == {"detail": {"code": "guard_unavailable"}}
    with pytest.raises(policy.PolicyDenied, match="guard_unavailable"):
        policy.reserve_model(uuid4(), "agent:plan", PAYLOAD)


def test_proxy_identity_ignores_arbitrary_forwarding_headers(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IP", "10.12.0.5")

    def request(peer):
        return Request(
            {
                "type": "http",
                "client": (peer, 12001),
                "headers": [
                    (b"x-real-ip", b"203.0.113.20"),
                    (b"x-forwarded-for", b"203.0.113.22"),
                ],
            }
        )

    assert client_address(request("192.0.2.10")) == "192.0.2.10"
    assert client_address(request("10.12.0.5")) == "203.0.113.20"


def test_registration_can_be_closed(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_SIGNUP_ENABLED", False)
    response = client.post(
        "/api/v1/users/signup",
        json={"email": "example@example.com", "password": "example-only"},
    )
    assert response.status_code == 403


@pytest.mark.usefixtures("guards")
def test_model_reservation_can_fail_before_any_http_call(monkeypatch):
    monkeypatch.setattr(settings, "MODEL_GLOBAL_TOKENS", 1)
    with pytest.raises(policy.PolicyDenied, match="model_budget_exhausted"):
        with policy.account_model(uuid4(), "agent:plan", PAYLOAD):
            pytest.fail("HTTP transport must not be entered after budget denial.")
