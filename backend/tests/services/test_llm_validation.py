import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from pydantic import HttpUrl, SecretStr

from app.core.config import settings
from app.services import llm


@pytest.fixture
def validation_dir(monkeypatch, tmp_path):
    run_id = uuid4()
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path)
    monkeypatch.setattr(settings, "LLM_VALIDATION_RUN_ID", run_id)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", SecretStr("mock-never-saved"))
    monkeypatch.setattr(settings, "OPENAI_MODEL", "deepseek-flash")
    monkeypatch.setattr(
        settings, "OPENAI_BASE_URL", HttpUrl("https://api.deepseek.com")
    )
    return tmp_path / ".llm-validation" / str(run_id)


def test_budget_caps_concurrent_and_later_requests(monkeypatch, validation_dir):
    monkeypatch.setattr(
        llm.httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(429, text="private provider response"),
    )

    def call(_index):
        try:
            llm.summarize_document("private document", task_id=uuid4())
        except llm.TransientLLMError:
            return "called"
        except llm.LLMError as exc:
            assert "budget exhausted" in str(exc)
            return "blocked"
        pytest.fail("The test provider should always fail.")

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(call, range(10)))
    assert results.count("called") == 6
    assert results.count("blocked") == 4
    assert call(10) == "blocked"
    slots = list(validation_dir.glob("*.jsonl"))
    assert len(slots) == 6
    for path in slots:
        record = path.read_text()
        assert "private" not in record and "mock-never-saved" not in record
        reserved, completed = map(json.loads, record.splitlines())
        assert reserved["task_id"] and reserved["attempt"] == 0
        assert completed["http_status"] == 429 and completed["response"] is None


def test_guard_blocks_wrong_target_or_missing_task(monkeypatch, validation_dir):
    monkeypatch.setattr(
        llm.httpx, "post", lambda *args, **kwargs: pytest.fail("unexpected network")
    )
    with pytest.raises(llm.LLMError, match="worker task"):
        llm.summarize_document("text")
    monkeypatch.setattr(settings, "OPENAI_BASE_URL", HttpUrl("http://mock-llm:8080/v1"))
    with pytest.raises(llm.LLMError, match="official DeepSeek"):
        llm.summarize_document("text", task_id=uuid4())
    assert not validation_dir.exists()


def test_truncated_response_records_available_usage(monkeypatch, validation_dir):
    monkeypatch.setattr(
        llm.httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [{"message": {"content": "{"}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        ),
    )
    task_id = uuid4()
    with pytest.raises(llm.LLMError, match="token limit"):
        llm.summarize_document("synthetic", task_id=task_id, attempt=1)
    reserved, completed = map(
        json.loads, (validation_dir / "01.jsonl").read_text().splitlines()
    )
    assert reserved["task_id"] == str(task_id) and reserved["attempt"] == 1
    assert completed["response"]["finish_reason"] == "length"
    assert completed["response"]["usage"]["completion_tokens"] == 5
    assert completed["response"]["usage"]["total_tokens"] is None
