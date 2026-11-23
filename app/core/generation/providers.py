"""LLM Provider (공통 인터페이스 + Adapter).

    provider.generate(messages, model, temperature, max_output_tokens) -> LLMResponse

- OpenAIProvider: OpenAI Chat Completions API (POST {OPENAI_BASE_URL}/chat/completions) 를 httpx 로 직접 호출.
  SDK 를 쓰지 않는 이유: 실제로 오가는 요청/응답 JSON 을 그대로 관찰하기 위해.
  모델명은 코드에 고정하지 않고 설정(OPENAI_MODEL, OPENAI_MODEL_B 또는 실험 설정)에서 받는다.
- MockProvider : API 키 없이 테스트하기 위한 결정적 가짜 LLM. 첫 번째 근거를 인용하는 답을 만든다.

API 키는 헤더에만 들어가며, Trace 에는 요청 body 와 응답만 기록한다.
비용: configs/pricing.yaml 에 팀이 확인한 단가를 넣으면 계산한다 (없으면 None — 단가를 추측하지 않음).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import httpx
import yaml

from app.cancellation import checkpoint
from app.config import OPENAI_API_BASE_URL, ROOT, get_settings
from app.storage import db


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    request: dict[str, Any]
    raw: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class LLMProvider(Protocol):
    name: str

    def generate(self, messages: list[dict[str, str]], model: str, temperature: float | None,
                 max_output_tokens: int) -> LLMResponse: ...


MODEL_LIST_TTL = 24 * 60 * 60


def _fetch_model_names(url: str, key: str) -> tuple[str, list[str]]:
    try:
        response = httpx.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=8)
        if response.status_code in (401, 403):
            return "denied", []
        response.raise_for_status()
        rows = response.json()["data"]
        if not isinstance(rows, list):
            raise ValueError("Expected a list of models")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return "unavailable", []
    return "ok", sorted({row["id"] for row in rows if isinstance(row, dict)
                         and isinstance(row.get("id"), str) and row["id"]})


def _model_options(names: list[str]) -> dict:
    # The list endpoint has no per-endpoint capabilities. Recognize embedding IDs
    # and omit dedicated speech, image and moderation families from chat suggestions.
    embeddings = [name for name in names if name.startswith("text-embedding-")]
    non_chat_prefixes = ("text-embedding-", "dall-e-", "gpt-image-", "chatgpt-image-", "whisper-", "tts-",
                         "omni-moderation-", "text-moderation-", "gpt-realtime", "gpt-audio", "sora-")
    non_chat_parts = ("-realtime", "-audio-preview", "-transcribe", "-tts", "-deep-research")
    chat = [name for name in names if not name.startswith(non_chat_prefixes)
            and not any(part in name for part in non_chat_parts)]
    return {"options": chat, "embedding_options": embeddings}


def openai_model_catalog(*, openai_api_key: str | None = None, refresh: bool = False) -> dict[str, Any]:
    """Read or refresh the shared catalog for the execution credential and endpoint."""
    settings = get_settings()
    default = os.getenv("OPENAI_MODEL", "").strip()
    configured = [default, os.getenv("OPENAI_MODEL_B", "").strip()]
    fallback = {"default": default,
                "options": list(dict.fromkeys(name for name in configured if name and not openai_api_key)),
                "embedding_options": []}
    key = openai_api_key or settings.openai_api_key
    if not key:
        return {**fallback, "status": "key_required"}
    base_url = OPENAI_API_BASE_URL if openai_api_key else settings.openai_base_url
    url = f"{base_url.rstrip('/')}/models"
    cache_key = hashlib.sha256(f"{url}\0{key}".encode()).hexdigest()
    requested_at = time.time()
    conn = db.get_conn()
    select = "SELECT fetched_at, models FROM openai_model_catalogs WHERE cache_key=?"

    def usable(row) -> bool:
        return row is not None and (row["fetched_at"] >= requested_at if refresh
                                    else time.time() < row["fetched_at"] + MODEL_LIST_TTL)

    def response(row, *, stale: bool = False) -> dict:
        fetched_at = row["fetched_at"]
        return {"default": default, **_model_options(json.loads(row["models"])), "status": "ok", "stale": stale,
                "fetched_at": datetime.fromtimestamp(fetched_at, timezone.utc).isoformat(),
                "expires_at": datetime.fromtimestamp(fetched_at + MODEL_LIST_TTL, timezone.utc).isoformat()}

    row = conn.execute(select, (cache_key,)).fetchone()
    if usable(row):
        return response(row)
    with db.operation_lock("openai_model_catalogs", cache_key, timeout=10) as acquired:
        row = conn.execute(select, (cache_key,)).fetchone()
        if usable(row):
            return response(row)
        if not acquired:
            return response(row, stale=True) if row else {**fallback, "status": "unavailable"}
        status, names = _fetch_model_names(url, key)
        if status == "unavailable" and row:
            return response(row, stale=True)
        if status == "denied":
            conn.execute("DELETE FROM openai_model_catalogs WHERE cache_key=?", (cache_key,))
        if status != "ok":
            return {**fallback, "status": status}
        fetched = {"fetched_at": time.time(), "models": db.dumps(names)}
        conn.execute("INSERT INTO openai_model_catalogs VALUES (?, ?, ?) ON CONFLICT(cache_key) DO UPDATE "
                     "SET fetched_at=excluded.fetched_at, models=excluded.models",
                     (cache_key, fetched["fetched_at"], fetched["models"]))
    return response(fetched)


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str | None = None, base_url: str | None = None, timeout: float = 120):
        s = get_settings()
        self.api_key = api_key or s.openai_api_key
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY 가 설정되지 않았습니다. .env 파일에 추가하세요.")
        self.url = (base_url or s.openai_base_url).rstrip("/") + "/chat/completions"
        self.timeout = timeout

    def _post(self, body: dict) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        for attempt in range(4):
            checkpoint()
            r = httpx.post(self.url, json=body, headers=headers, timeout=self.timeout)
            checkpoint()
            if r.status_code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            return r
        return r

    def generate(self, messages, model, temperature, max_output_tokens) -> LLMResponse:
        if not model:
            raise ValueError("LLM 모델명이 비어 있습니다. 설정의 generation.model 또는 OPENAI_MODEL 을 지정하세요.")
        body: dict[str, Any] = {"model": model, "messages": messages, "max_completion_tokens": max_output_tokens}
        if temperature is not None:
            body["temperature"] = temperature
        notes: list[str] = []
        t0 = time.perf_counter()
        r = self._post(body)
        if r.status_code == 400 and "temperature" in body and "temperature" in r.text:
            # 일부 모델(추론 모델 등)은 temperature 변경을 지원하지 않는다 → 제거 후 재시도하고 기록
            body.pop("temperature")
            notes.append("model rejected temperature; retried without it")
            r = self._post(body)
        latency = (time.perf_counter() - t0) * 1000
        if r.status_code in (401, 403):
            raise RuntimeError(f"OpenAI API error {r.status_code}: 인증 또는 접근 권한을 확인하세요.")
        if r.status_code >= 400:
            detail = r.text.replace(self.api_key, "***")[:500]
            raise RuntimeError(f"OpenAI API error {r.status_code}: {detail}")
        data = r.json()
        choice = data["choices"][0]
        usage = data.get("usage") or {}
        if choice.get("finish_reason") == "length":
            notes.append("finish_reason=length (max_output_tokens 부족)")
        return LLMResponse(text=choice["message"].get("content") or "", input_tokens=usage.get("prompt_tokens", 0),
                           output_tokens=usage.get("completion_tokens", 0), latency_ms=latency,
                           request=body, raw=data, notes=notes)


class MockProvider:
    """결정적 Mock: 근거가 있으면 첫 근거 라벨을 인용, 없으면 근거 부족."""
    name = "mock"

    def generate(self, messages, model, temperature, max_output_tokens) -> LLMResponse:
        user = messages[-1]["content"]
        labels = re.findall(r"^\[(C\d+)\]", user, flags=re.M)
        if labels:
            first = re.search(r"^\[C1\].*?내용:\n(.*?)(?:\n\n---|\Z)", user, flags=re.S | re.M)
            snippet = (first.group(1).strip().split("\n")[0] if first else "")[:80]
            text = f"(Mock 답변) 매뉴얼에 따르면: {snippet} [{labels[0]}]"
        else:
            text = "[근거 부족] (Mock) 제공된 근거가 없습니다."
        n_in = sum(len(m["content"]) for m in messages) // 2
        return LLMResponse(text=text, input_tokens=n_in, output_tokens=len(text) // 2, latency_ms=1.0,
                           request={"model": model or "mock", "messages": messages})


def get_provider(name: str, *, openai_api_key: str | None = None) -> LLMProvider:
    if name == "openai":
        return OpenAIProvider(api_key=openai_api_key, base_url=OPENAI_API_BASE_URL if openai_api_key else None)
    if name == "mock":
        return MockProvider()
    raise ValueError(f"unknown provider {name}")


def openai_cache_scope(api_key: str | None) -> tuple[str, str]:
    settings = get_settings()
    base_url = OPENAI_API_BASE_URL if api_key else settings.openai_base_url
    credential = api_key or settings.openai_api_key or ""
    return base_url.rstrip("/"), hashlib.sha256(credential.encode()).hexdigest()


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """configs/pricing.yaml:  <model>: {input_per_1m: 0.0, output_per_1m: 0.0}  (USD, 팀이 공식 가격표 확인 후 입력)"""
    p = Path(ROOT / "configs" / "pricing.yaml")
    if not p.exists():
        return None
    table = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    price = table.get(model)
    if not price:
        return None
    return input_tokens / 1e6 * float(price["input_per_1m"]) + output_tokens / 1e6 * float(price["output_per_1m"])
