"""LLM Provider (공통 인터페이스 + Adapter).

    provider.generate(messages, model, temperature, max_output_tokens, *, retry_without_reasoning=False)
        -> LLMResponse

- OpenAIProvider: OpenAI Chat Completions API (POST {OPENAI_BASE_URL}/chat/completions) 를 httpx 로 직접 호출.
  SDK 를 쓰지 않는 이유: 실제로 오가는 요청/응답 JSON 을 그대로 관찰하기 위해.
  주소·키·모델명은 호출하는 쪽(연산자)이 설정에서 골라 넘긴다.
  retry_without_reasoning: 추론 모델이 출력 한도를 추론에 모두 써서 본문이 비면, 같은 한도로
  reasoning_effort=none 을 넣어 한 번 더 요청한다 (어느 모델에 켤지는 설정이 정한다).
- MockProvider : API 키 없이 테스트하기 위한 결정적 가짜 LLM. 첫 번째 근거를 인용하는 답을 만든다.
  근거는 prompts.context_blocks 로 읽는다 (format_context 와 같은 형식).

API 키는 헤더에만 들어가며, Trace 에는 요청 body 와 응답만 기록한다.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.generation.prompts import INSUFFICIENT_MARKER, context_blocks
from app.core.http import ProviderAuthenticationError, collect_http_attempts, http_attempts_snapshot, post_with_retry
from app.observability.provider_usage import record_generation


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    request: dict[str, Any]
    raw: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    http_attempts: list[dict[str, Any]] = field(default_factory=list)


class LLMProvider(Protocol):
    name: str

    def generate(self, messages: list[dict[str, str]], model: str, temperature: float | None,
                 max_output_tokens: int, *, retry_without_reasoning: bool = False) -> LLMResponse: ...


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str | None, base_url: str, timeout: float = 120):
        if not api_key:
            raise RuntimeError("OpenAI API 키가 없습니다. 접속 설정에서 키를 넣거나 서버의 OPENAI_API_KEY 를 설정하세요.")
        self.api_key = api_key
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.timeout = timeout

    def _post(self, body: dict) -> httpx.Response:
        return post_with_retry(self.url, json=body, headers={"Authorization": f"Bearer {self.api_key}"},
                               timeout=self.timeout)

    def _completion(self, body: dict[str, Any], notes: list[str]) -> dict:
        r = self._post(body)
        if r.status_code == 400 and "temperature" in body and "temperature" in r.text:
            # 일부 모델(추론 모델 등)은 temperature 변경을 지원하지 않는다 → 제거 후 재시도하고 기록
            body.pop("temperature")
            notes.append("model rejected temperature; retried without it")
            r = self._post(body)
        if r.status_code == 401:
            raise ProviderAuthenticationError("OpenAI API error 401: API 키 인증을 확인하세요.")
        if r.status_code == 403:
            raise RuntimeError("OpenAI API error 403: 인증 또는 접근 권한을 확인하세요.")
        if r.status_code >= 400:
            detail = r.text.replace(self.api_key, "***")[:500]
            raise RuntimeError(f"OpenAI API error {r.status_code}: {detail}")
        data = r.json()
        record_generation(body["model"], data.get("model"), data.get("usage") or {})
        return data

    def generate(self, messages, model, temperature, max_output_tokens, *,
                 retry_without_reasoning: bool = False) -> LLMResponse:
        with collect_http_attempts() as attempts:
            try:
                result = self._generate(messages, model, temperature, max_output_tokens,
                                        retry_without_reasoning=retry_without_reasoning)
            except BaseException as exc:
                # Preserve diagnostics without wrapping the original error/cancellation.
                exc.http_attempts = http_attempts_snapshot(attempts)
                raise
        result.http_attempts = http_attempts_snapshot(attempts)
        return result

    def _generate(self, messages, model, temperature, max_output_tokens, *,
                  retry_without_reasoning: bool = False) -> LLMResponse:
        if not model:
            raise ValueError("LLM 모델명이 비어 있습니다. 설정의 generation.params.model 을 지정하세요.")
        body: dict[str, Any] = {"model": model, "messages": messages, "max_completion_tokens": max_output_tokens}
        if temperature is not None:
            body["temperature"] = temperature
        notes: list[str] = []
        t0 = time.perf_counter()
        data = self._completion(body, notes)
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
        usage = data.get("usage") or {}
        input_tokens, output_tokens = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        if retry_without_reasoning and choice.get("finish_reason") == "length" and not text.strip():
            body["reasoning_effort"] = "none"
            notes.append("첫 요청에서 출력 한도를 소진해 같은 한도로 추론 없이 한 번 더 실행했습니다.")
            data = self._completion(body, notes)
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
            usage = data.get("usage") or {}
            input_tokens += usage.get("prompt_tokens", 0)
            output_tokens += usage.get("completion_tokens", 0)
        if not text.strip():
            if choice.get("finish_reason") == "length":
                raise RuntimeError(f"출력 한도 {max_output_tokens:,}토큰 안에서 답변을 생성하지 못했습니다. "
                                   "최대 출력 토큰을 높여 다시 실행하세요.")
            raise RuntimeError("모델이 답변 본문을 반환하지 않았습니다. 다시 실행해 주세요.")
        if choice.get("finish_reason") == "length":
            notes.append("finish_reason=length (max_output_tokens 부족)")
        return LLMResponse(text=text, input_tokens=input_tokens, output_tokens=output_tokens,
                           latency_ms=(time.perf_counter() - t0) * 1000,
                           request=body, raw=data, notes=notes)


class MockProvider:
    """결정적 Mock: 근거가 있으면 첫 근거 라벨을 인용, 없으면 근거 부족."""
    name = "mock"

    def generate(self, messages, model, temperature, max_output_tokens, *,
                 retry_without_reasoning: bool = False) -> LLMResponse:
        blocks = context_blocks(messages[-1]["content"])
        if blocks:
            label, content = blocks[0]
            snippet = content.strip().split("\n")[0][:80]
            text = f"(Mock 답변) 매뉴얼에 따르면: {snippet} [{label}]"
        else:
            text = f"{INSUFFICIENT_MARKER} (Mock) 제공된 근거가 없습니다."
        n_in = sum(len(m["content"]) for m in messages) // 2
        return LLMResponse(text=text, input_tokens=n_in, output_tokens=len(text) // 2, latency_ms=1.0,
                           request={"model": model, "messages": messages})


def get_provider(name: str, *, api_key: str | None = None, base_url: str = "") -> LLMProvider:
    if name == "openai":
        return OpenAIProvider(api_key=api_key, base_url=base_url)
    if name == "mock":
        return MockProvider()
    raise ValueError(f"알 수 없는 LLM 공급자 {name}")
