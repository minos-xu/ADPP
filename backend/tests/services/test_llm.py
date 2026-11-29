import json

import httpx
import pytest
from pydantic import HttpUrl, SecretStr

from app.core.config import settings
from app.services import llm

SUMMARY = {
    "summary": "An example",
    "key_points": ["A key point"],
    "key_information": {"document_type": "memo", "main_topic": "testing"},
}


@pytest.fixture(autouse=True)
def mock_provider_settings(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", SecretStr("mock-key-only"))
    monkeypatch.setattr(settings, "OPENAI_MODEL", "mock-document-model")
    monkeypatch.setattr(settings, "OPENAI_BASE_URL", HttpUrl("http://model.test/v1"))


def test_model_request_and_response(monkeypatch):
    def post(url, *, headers, timeout, **kwargs):
        payload = kwargs["json"]
        assert url == "http://model.test/v1/chat/completions"
        assert headers["Authorization"] == "Bearer mock-key-only"
        assert payload["model"] == "mock-document-model"
        assert "thinking" not in payload
        assert payload["response_format"] == {"type": "json_object"}
        assert timeout == settings.LLM_TIMEOUT
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(SUMMARY)}}]}
        )

    monkeypatch.setattr(llm.httpx, "post", post)
    assert llm.summarize_document("document").model_dump() == SUMMARY


@pytest.mark.parametrize(
    "model_output", ["not-json", " ", json.dumps({"summary": "missing fields"})]
)
def test_bad_model_output(monkeypatch, model_output):
    response = httpx.Response(
        200, json={"choices": [{"message": {"content": model_output}}]}
    )
    monkeypatch.setattr(llm.httpx, "post", lambda *args, **kwargs: response)
    with pytest.raises(llm.LLMError) as failure:
        llm.summarize_document("document")
    assert not isinstance(failure.value, llm.TransientLLMError)


@pytest.mark.parametrize("status", [401, 429, 503])
def test_http_failure_classification(monkeypatch, status):
    monkeypatch.setattr(
        llm.httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(status, text="private body"),
    )
    error_type = llm.LLMError if status == 401 else llm.TransientLLMError
    with pytest.raises(error_type) as failure:
        llm.summarize_document("document")
    assert "private body" not in str(failure.value)
    if status == 401:
        assert not isinstance(failure.value, llm.TransientLLMError)


@pytest.mark.parametrize("exception", [httpx.ReadTimeout, httpx.ConnectError])
def test_transient_transport_failure(monkeypatch, exception):
    def broken(*_args, **_kwargs):
        raise exception("provider credentials must not leak")

    monkeypatch.setattr(llm.httpx, "post", broken)
    with pytest.raises(llm.TransientLLMError) as failure:
        llm.summarize_document("document")
    assert "credentials" not in str(failure.value)


def test_missing_configuration_does_not_call_network(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    monkeypatch.setattr(
        llm.httpx, "post", lambda *args, **kwargs: pytest.fail("unexpected model call")
    )
    with pytest.raises(llm.LLMError, match="not configured"):
        llm.summarize_document("document")


def test_deepseek_uses_json_example_and_optional_thinking(monkeypatch):
    from app.document_schemas import KeyInformation

    monkeypatch.setattr(
        settings, "OPENAI_BASE_URL", HttpUrl("https://api.deepseek.com")
    )
    monkeypatch.setattr(settings, "OPENAI_MODEL", "deepseek-flash")
    monkeypatch.setattr(settings, "LLM_MAX_OUTPUT_TOKENS", 512)
    calls = []

    def post(url, **kwargs):
        assert url == "https://api.deepseek.com/chat/completions"
        assert not kwargs["follow_redirects"]
        payload = kwargs["json"]
        calls.append(payload)
        assert payload["max_tokens"] == 512
        assert payload["response_format"] == {"type": "json_object"}
        assert all(
            field in payload["messages"][0]["content"]
            for field in KeyInformation.model_fields
        )
        assert json.loads(payload["messages"][1]["content"]) == {
            "document": "synthetic"
        }
        return httpx.Response(
            200,
            json={
                "model": "deepseek-reported-model",
                "choices": [
                    {
                        "message": {"content": json.dumps(SUMMARY)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 9,
                    "total_tokens": 21,
                },
            },
        )

    monkeypatch.setattr(llm.httpx, "post", post)
    summary = llm.summarize_document("synthetic")
    assert calls[0]["thinking"] == {"type": "disabled"}
    assert summary.model_dump() == SUMMARY
    assert summary.model_response.model == "deepseek-reported-model"
    assert summary.model_response.usage.total_tokens == 21
    assert summary.model_response.usage.prompt_cache_hit_tokens is None

    monkeypatch.setattr(settings, "DEEPSEEK_DISABLE_THINKING", False)
    llm.summarize_document("synthetic")
    assert "thinking" not in calls[1]


@pytest.mark.parametrize(
    ("finish_reason", "content", "message"),
    [
        ("length", json.dumps(SUMMARY), "token limit"),
        ("stop", None, "empty content"),
        ("stop", "", "empty content"),
        ("content_filter", json.dumps(SUMMARY), "did not finish"),
    ],
)
def test_incomplete_completion_is_permanent(
    monkeypatch, finish_reason, content, message
):
    response = httpx.Response(
        200,
        json={
            "choices": [
                {"message": {"content": content}, "finish_reason": finish_reason}
            ]
        },
    )
    monkeypatch.setattr(llm.httpx, "post", lambda *args, **kwargs: response)
    with pytest.raises(llm.LLMError, match=message) as failure:
        llm.summarize_document("document")
    assert not isinstance(failure.value, llm.TransientLLMError)


@pytest.mark.parametrize(
    ("status", "message"), [(400, "parameters"), (402, "balance"), (422, "parameters")]
)
def test_provider_permanent_errors_do_not_expose_response(monkeypatch, status, message):
    monkeypatch.setattr(
        llm.httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(status, text="private body"),
    )
    with pytest.raises(llm.LLMError, match=message) as failure:
        llm.summarize_document("document")
    assert not isinstance(failure.value, llm.TransientLLMError)
    assert str(status) in str(failure.value)
    assert "private body" not in str(failure.value)
