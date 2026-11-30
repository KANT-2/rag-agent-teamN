"""Run pinned GGUF weights locally; install the optional backend on the execution host."""
from __future__ import annotations

import os
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, Field

from app.config import get_settings
from app.core.files import sha256_file
from app.operators import operator


class LocalGGUFParams(BaseModel):
    model_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", title="GGUF 파일 SHA-256")
    backend_version: Literal["0.3.38"] = "0.3.38"
    context_window: int = Field(4096, ge=512, le=32768, title="모델 문맥 창")
    max_output_tokens: int = Field(192, ge=1, le=4096, title="최대 출력 토큰")
    threads: int = Field(3, ge=1, le=32, title="CPU 스레드 수")


_model_lock = Lock()


@lru_cache(maxsize=1)
def _load(path: Path, digest: str, backend_version: str, context_window: int, threads: int):
    if not path.is_file():
        raise ValueError(f"RAG_GGUF_DIR에 {digest}.gguf 파일이 필요합니다.")
    if sha256_file(path) != digest:
        raise ValueError("GGUF 파일의 SHA-256이 설정값과 다릅니다.")
    from llama_cpp import Llama

    if version("llama-cpp-python") != backend_version:
        raise ValueError(f"llama-cpp-python=={backend_version}이 필요합니다.")
    return Llama(model_path=str(path), n_ctx=context_window, n_threads=threads, n_threads_batch=threads,
                 n_batch=256, n_gpu_layers=0, seed=42, verbose=False)


@operator("generate", "local_gguf", "로컬 GGUF 답변 생성", LocalGGUFParams,
          "파일 해시로 고정한 로컬 모델의 채팅 템플릿으로 답합니다. CPU에서 greedy decoding을 사용합니다.",
          cache="llm_generation", trace_name="llm_generation")
def local_gguf(messages, p: LocalGGUFParams, ctx):
    directory = Path(os.getenv("RAG_GGUF_DIR") or get_settings().artifact_dir / "models")
    path = directory / f"{p.model_sha256}.gguf"
    start = perf_counter()
    with _model_lock:
        model = _load(path, p.model_sha256, p.backend_version, p.context_window, p.threads)
        completion = model.create_chat_completion(messages=messages, temperature=0.0, seed=42,
                                                  max_tokens=p.max_output_tokens)
    choice = completion["choices"][0]
    usage = completion["usage"]
    reason = choice["finish_reason"]
    return {"text": choice["message"]["content"] or "", "input_tokens": usage["prompt_tokens"],
            "output_tokens": usage["completion_tokens"], "latency_ms": (perf_counter() - start) * 1000,
            "cost_usd": 0.0, "request": {**p.model_dump(), "temperature": 0.0, "seed": 42},
            "raw": completion, "notes": [f"finish_reason={reason}"], "http_attempts": []}
