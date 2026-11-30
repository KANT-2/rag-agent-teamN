from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.operators import get
from app.operators.local_gguf_ops import LocalGGUFParams, _load, local_gguf


def test_pinned_model_file(tmp_path):
    with pytest.raises(ValidationError):
        LocalGGUFParams(model_sha256="../model")
    p = get("generate", "local_gguf").parse({"model_sha256": "a" * 64})
    path = tmp_path / f"{p.model_sha256}.gguf"
    args = (path, p.model_sha256, p.backend_version, p.context_window, p.threads)
    with pytest.raises(ValueError, match="필요"):
        _load(*args)
    path.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="SHA-256"):
        _load(*args)


def test_generation_reports_backend_tokens_and_stop_reason(monkeypatch, tmp_path):
    p = LocalGGUFParams(model_sha256="b" * 64)
    request = {}
    def chat(**kwargs):
        request.update(kwargs)
        return {"choices": [{"message": {"content": "근거 [C1]"}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 16, "completion_tokens": 4}}
    monkeypatch.setenv("RAG_GGUF_DIR", str(tmp_path))
    monkeypatch.setattr("app.operators.local_gguf_ops._load", lambda *args: SimpleNamespace(create_chat_completion=chat))
    result = local_gguf([{"role": "user", "content": "질문"}], p, None)
    assert (result["input_tokens"], result["output_tokens"], result["notes"]) == (16, 4, ["finish_reason=length"])
    assert request["temperature"] == 0 and request["max_tokens"] == p.max_output_tokens
