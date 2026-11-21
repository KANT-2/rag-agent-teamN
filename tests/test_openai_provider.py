"""OpenAI Adapter 단위 테스트 (네트워크 호출 없이 httpx.post 를 가짜로 대체)."""
import httpx
import pytest

from app.config import OPENAI_API_BASE_URL, EmbedConfig, get_settings
from app.core.embedding.embedders import get_embedder
from app.core.generation import providers
from app.observability.tracer import redact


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


@pytest.fixture()
def provider(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret")
    from app import config
    config.get_settings.cache_clear()
    yield providers.OpenAIProvider()
    config.get_settings.cache_clear()


def test_request_shape_and_usage(provider, monkeypatch):
    fake = FakePost([(200, OK)])
    monkeypatch.setattr(providers.httpx, "post", fake)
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
    monkeypatch.setattr(providers.httpx, "post", fake)
    r = provider.generate([{"role": "user", "content": "q"}], "m", 0.0, 10)
    assert "temperature" not in fake.calls[1]["json"]
    assert r.notes and "temperature" in r.notes[0]


def test_api_error_raises(provider, monkeypatch):
    monkeypatch.setattr(providers.httpx, "post", FakePost([(401, {"error": {"message": "bad key"}})]))
    with pytest.raises(RuntimeError, match="401"):
        provider.generate([{"role": "user", "content": "q"}], "m", None, 10)


def test_empty_model_rejected(provider):
    with pytest.raises(ValueError):
        provider.generate([{"role": "user", "content": "q"}], "", None, 10)


def test_missing_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from app import config
    config.get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        providers.OpenAIProvider()
    config.get_settings.cache_clear()


def test_redact_secrets():
    out = redact({"api_key": "sk-1", "headers": {"Authorization": "Bearer x"}, "input_tokens": 5})
    assert out == {"api_key": "***", "headers": {"Authorization": "***"}, "input_tokens": 5}


def test_openai_embeddings_use_the_current_credential(monkeypatch, lab_env):
    monkeypatch.setenv("OPENAI_API_KEY", "server-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://proxy.example/v1")
    get_settings.cache_clear()
    response = {"data": [{"index": 0, "embedding": [0.0, 1.0]}], "usage": {"total_tokens": 2}}
    fake = FakePost([(200, response)] * 3)
    monkeypatch.setattr(httpx, "post", fake)
    cfg = EmbedConfig(provider="openai", model="embedding-test")
    for key in ("first-browser-key", "second-browser-key", None):
        embedder = get_embedder(cfg, openai_api_key=key)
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

    from app.config import EmbedConfig
    from app.core.embedding.embedders import OpenAIEmbedder
    from app.operators.embed_ops import OpenAIParams

    for settings in (OpenAIParams, lambda **params: EmbedConfig(provider="openai", **params)):
        assert settings(model="text-embedding-3-large", dim=3072, batch_size=2048).dim == 3072
        assert settings(model="text-embedding-3-small", dim=1, batch_size=1).dim == 1
        for params in ({"model": "text-embedding-3-small", "dim": 1537},
                       {"model": "text-embedding-3-large", "dim": 0},
                       {"model": "text-embedding-ada-002", "dim": 512},
                       {"model": "text-embedding-3-small", "batch_size": 2049}):
            with pytest.raises(ValidationError):
                settings(**params)

    calls = []
    embedder = OpenAIEmbedder(EmbedConfig(provider="openai", model="text-embedding-ada-002", dim=1536, batch_size=2),
                              openai_api_key="test-key")

    def post(url, *, json, **kwargs):
        assert "dimensions" not in json
        calls.append(json["input"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "data": [{"index": i, "embedding": [1.0] * 1536} for i in range(len(json["input"]))],
        })

    monkeypatch.setattr(httpx, "post", post)
    assert embedder.embed_passages(["a", "b", "c"]).shape == (3, 1536)
    assert calls == [["a", "b"], ["c"]]
    calls.clear()
    monkeypatch.setattr("app.core.embedding.embedders.OPENAI_EMBEDDING_REQUEST_TOKENS", 10)
    assert np.isfinite(embedder.embed_passages(["123456", "123456", "7"])).all()
    assert calls == [["123456"], ["123456", "7"]]
