"""OpenAI Adapter 단위 테스트 (네트워크 호출 없이 HTTP 전송 함수를 가짜로 대체)."""
import httpx
import pytest

from app.config import OPENAI_API_BASE_URL
from app.core.generation import providers
from app.core import http as external_http
from app.observability.provider_usage import collect_usage
from app.observability.tracer import redact
from app.operators.embed_ops import get_embedder


class FakePost:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, json, headers, timeout):
        self.calls.append({"url": url, "json": dict(json), "headers": headers})
        status, body = self.responses.pop(0)
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))


OK = {"choices": [{"message": {"content": "답 [C1]"}, "finish_reason": "stop"}],
      "usage": {"prompt_tokens": 120, "completion_tokens": 8}}
LUNA_LENGTH = {
    "model": "gpt-6-luna",
    "choices": [{"message": {"content": None}, "finish_reason": "length"}],
    "usage": {"prompt_tokens": 120, "completion_tokens": 800, "completion_tokens_details": {"reasoning_tokens": 800}},
}


@pytest.fixture()
def provider():
    return providers.OpenAIProvider("sk-test-secret", OPENAI_API_BASE_URL)


def test_request_shape_and_usage(provider, monkeypatch):
    fake = FakePost([(200, OK)])
    monkeypatch.setattr(external_http, "_post", fake)
    r = provider.generate([{"role": "user", "content": "q"}], "some-model", 0.0, 300)
    call = fake.calls[0]
    assert call["url"].endswith("/chat/completions")
    assert call["json"] == {"model": "some-model", "messages": [{"role": "user", "content": "q"}],
                            "max_completion_tokens": 300, "temperature": 0.0}
    assert call["headers"]["Authorization"] == "Bearer sk-test-secret"
    assert "sk-test-secret" not in str(r.request)              # Trace 에 남는 request 에는 키 없음
    assert (r.text, r.input_tokens, r.output_tokens) == ("답 [C1]", 120, 8)


def test_temperature_rejected_retry(provider, monkeypatch):
    err = {"error": {"message": "Unsupported value: 'temperature' does not support 0.0", "param": "temperature"}}
    fake = FakePost([(400, err), (200, OK)])
    monkeypatch.setattr(external_http, "_post", fake)
    r = provider.generate([{"role": "user", "content": "q"}], "m", 0.0, 10)
    assert "temperature" not in fake.calls[1]["json"]
    assert r.notes and "temperature" in r.notes[0]


def test_reasoning_only_completion_is_retried_when_enabled_and_counts_both_calls(provider, monkeypatch):
    fake = FakePost([(200, LUNA_LENGTH), (200, {**OK, "model": "gpt-6-luna"})])
    monkeypatch.setattr(external_http, "_post", fake)
    with collect_usage("gpt-6-luna", "text-embedding-3-small") as usage:
        result = provider.generate([{"role": "user", "content": "q"}], "gpt-6-luna", None, 800,
                                   retry_without_reasoning=True)
    assert result.text == "답 [C1]" and result.notes
    assert "reasoning_effort" not in fake.calls[0]["json"]
    assert fake.calls[1]["json"]["reasoning_effort"] == "none"
    assert all(call["json"]["max_completion_tokens"] == 800 for call in fake.calls)
    assert usage.generation_calls == 2
    assert (result.input_tokens, result.output_tokens) == (usage.input_tokens, usage.output_tokens) == (240, 808)


def test_empty_retry_is_not_reported_as_an_answer(provider, monkeypatch):
    fake = FakePost([(200, LUNA_LENGTH), (200, LUNA_LENGTH)])
    monkeypatch.setattr(external_http, "_post", fake)
    with pytest.raises(RuntimeError, match="출력 한도 800토큰"):
        provider.generate([{"role": "user", "content": "q"}], "gpt-6-luna", None, 800, retry_without_reasoning=True)
    assert len(fake.calls) == 2


def test_reasoning_retry_is_off_by_default(provider, monkeypatch):
    fake = FakePost([(200, LUNA_LENGTH)])
    monkeypatch.setattr(external_http, "_post", fake)
    with pytest.raises(RuntimeError, match="출력 한도 800토큰"):
        provider.generate([{"role": "user", "content": "q"}], "gpt-6-luna", None, 800)
    assert len(fake.calls) == 1


def test_api_error_raises(provider, monkeypatch):
    monkeypatch.setattr(external_http, "_post", FakePost([(401, {"error": {"message": "bad key"}})]))
    with pytest.raises(RuntimeError, match="401"):
        provider.generate([{"role": "user", "content": "q"}], "m", None, 10)


def test_empty_model_rejected(provider):
    with pytest.raises(ValueError):
        provider.generate([{"role": "user", "content": "q"}], "", None, 10)


def test_missing_key():
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        providers.OpenAIProvider(None, OPENAI_API_BASE_URL)


def test_redact_secrets():
    out = redact({"api_key": "sk-1", "headers": {"Authorization": "Bearer x"}, "input_tokens": 5})
    assert out == {"api_key": "***", "headers": {"Authorization": "***"}, "input_tokens": 5}


def test_openai_embeddings_use_the_current_credential(monkeypatch, lab_env, set_env):
    set_env(OPENAI_API_KEY="server-key", OPENAI_BASE_URL="https://proxy.example/v1")
    response = {"data": [{"index": 0, "embedding": [0.0, 1.0]}], "usage": {"total_tokens": 2}}
    fake = FakePost([(200, response)] * 3)
    monkeypatch.setattr(external_http, "_post", fake)
    for key in ("first-browser-key", "second-browser-key", None):
        embedder = get_embedder("openai", {"model": "embedding-test"}, openai_api_key=key)
        assert embedder.embed_query("query").tolist() == [0.0, 1.0]
        assert embedder.dim == 2
    assert [call["headers"]["Authorization"] for call in fake.calls] == [
        "Bearer first-browser-key", "Bearer second-browser-key", "Bearer server-key",
    ]
    assert [call["url"] for call in fake.calls] == [
        f"{OPENAI_API_BASE_URL}/embeddings", f"{OPENAI_API_BASE_URL}/embeddings",
        "https://proxy.example/v1/embeddings",
    ]
def test_embedding_constraints_follow_the_model(monkeypatch):
    import numpy as np
    from pydantic import ValidationError

    from app.core.embedding.embedders import OpenAIEmbedder
    from app.operators.embed_ops import OpenAIParams

    assert OpenAIParams(model="text-embedding-3-large", dim=3072, batch_size=2048).dim == 3072
    assert OpenAIParams(model="text-embedding-3-small", dim=1, batch_size=1).dim == 1
    for params in ({"model": "text-embedding-3-small", "dim": 1537},
                   {"model": "text-embedding-3-large", "dim": 0},
                   {"model": "text-embedding-ada-002", "dim": 512},
                   {"model": "text-embedding-3-small", "batch_size": 2049}):
        with pytest.raises(ValidationError):
            OpenAIParams(**params)

    calls = []
    embedder = OpenAIEmbedder("text-embedding-ada-002", api_key="test-key", base_url=OPENAI_API_BASE_URL, dim=1536,
                              batch_size=2)

    def post(url, *, json, **kwargs):
        assert "dimensions" not in json
        calls.append(json["input"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "data": [{"index": i, "embedding": [1.0] * 1536} for i in range(len(json["input"]))],
        })

    monkeypatch.setattr(external_http, "_post", post)
    assert embedder.embed_passages(["a", "b", "c"]).shape == (3, 1536)
    assert calls == [["a", "b"], ["c"]]
    calls.clear()
    monkeypatch.setattr("app.core.embedding.embedders.OPENAI_EMBEDDING_REQUEST_BYTES", 10)
    assert np.isfinite(embedder.embed_passages(["123456", "123456", "7"])).all()
    assert calls == [["123456"], ["123456", "7"]]


def test_omitted_temperature_needs_one_request_and_records_attempt(provider, monkeypatch):
    fake = FakePost([(200, OK)])
    monkeypatch.setattr(external_http, "_post", fake)
    result = provider.generate([{"role": "user", "content": "q"}], "gpt-6-luna", None, 300)
    assert len(fake.calls) == 1 and "temperature" not in fake.calls[0]["json"]
    assert [r["status_code"] for r in result.http_attempts] == [200]
    assert "sk-test-secret" not in str(result.http_attempts)


def test_temperature_fallback_exposes_both_http_attempts(provider, monkeypatch):
    fake = FakePost([(400, {"error": {"message": "unsupported temperature"}}), (200, OK)])
    monkeypatch.setattr(external_http, "_post", fake)
    result = provider.generate([{"role": "user", "content": "q"}], "m", 0, 300)
    assert [r["status_code"] for r in result.http_attempts] == [400, 200]



@pytest.mark.parametrize("failure,statuses,error_type", [
    ("authentication", [401], RuntimeError),
    ("transport_timeout", [None], httpx.ReadTimeout),
    ("retry_exhausted", [503, 503, 503, 503], RuntimeError),
])
def test_failed_generation_attempts_persist_in_trace(
        failure, statuses, error_type, lab_env, test_cfg, monkeypatch):
    from app.config import Step
    from app.observability.tracer import Tracer
    from app.pipeline.online import QueryContext, call_op
    from app.storage import trace_records

    transport_error = httpx.ReadTimeout("transport unavailable")

    def timeout(*args, **kwargs):
        raise transport_error

    fake = timeout if failure == "transport_timeout" else FakePost([
        (status, {"error": {"message": "upstream unavailable"}}) for status in statuses
    ])
    monkeypatch.setattr(external_http, "_post", fake)
    monkeypatch.setattr(external_http.time, "sleep", lambda _: None)
    tracer = Tracer()
    ctx = QueryContext(test_cfg, None, tracer, "q", openai_api_key="sk-test-secret")
    step = Step(op="openai", params={"model": "m", "temperature": None, "max_output_tokens": 20})
    messages = [{"role": "user", "content": "private-request-body"}]

    with external_http.collect_http_attempts() as outer, pytest.raises(error_type) as error:
        call_op(ctx, "generate", step, (messages,), name="llm_generation", after=None,
                input_view={"message_count": 1}, key_input=messages)

    stage, = trace_records.load_stages(tracer.trace_id)
    reference = stage["output_reference"]
    records = reference["inline"]["http_attempts"]
    assert stage["status"] == "error"
    assert reference["summary"]["http_attempt_count"] == len(statuses)
    assert records == error.value.http_attempts == outer
    assert [r["status_code"] for r in records] == statuses
    assert [r["sequence"] for r in records] == list(range(1, len(statuses) + 1))
    assert [r["retry_attempt"] for r in records] == list(range(1, len(statuses) + 1))
    assert all(r["latency_ms"] >= 0 for r in records)
    assert all(set(r) == {"sequence", "retry_attempt", "status_code", "error_type", "latency_ms"}
               for r in records)
    assert "private-request-body" not in str(reference) and "sk-test-secret" not in str(reference)
    assert "https://" not in str(reference) and "Authorization" not in str(reference)
    assert ctx.stage is None and ctx.note == {}
    if failure == "transport_timeout":
        assert error.value is transport_error
        assert records[0]["error_type"] == "ReadTimeout"
    else:
        assert all(r["error_type"] is None for r in records)
