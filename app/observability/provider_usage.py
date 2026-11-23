"""Actual API usage collected only for invocations that request it."""
from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date


class UsageUnavailable(RuntimeError):
    pass


class UnexpectedProviderModel(RuntimeError):
    pass


@dataclass
class ProviderUsage:
    generation_calls: int = 0
    embedding_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


_active: ContextVar[tuple[ProviderUsage, str, str] | None] = ContextVar("actual_provider_usage", default=None)


@contextmanager
def collect_usage(generation_model: str, embedding_model: str) -> Iterator[ProviderUsage]:
    usage = ProviderUsage()
    token = _active.set((usage, generation_model, embedding_model))
    try:
        yield usage
    finally:
        _active.reset(token)


def _dated_snapshot(reported: object, expected: str) -> bool:
    if not isinstance(reported, str) or not re.fullmatch(re.escape(expected) + r"-[0-9]{4}-[0-9]{2}-[0-9]{2}", reported):
        return False
    try:
        date.fromisoformat(reported[-10:])
    except ValueError:
        return False
    return True


def record_generation(requested: str, reported: object, value: object) -> None:
    active = _active.get()
    if active is None:
        return
    counter, expected, _ = active
    if requested != expected or (reported != expected and not _dated_snapshot(reported, expected)):
        raise UnexpectedProviderModel("생성 API 응답에서 채점 모델을 확인할 수 없습니다.")
    if not isinstance(value, dict):
        raise UsageUnavailable("생성 API 응답에 토큰 사용량이 없습니다.")
    inputs, outputs = value.get("prompt_tokens"), value.get("completion_tokens")
    if type(inputs) is not int or type(outputs) is not int or inputs <= 0 or outputs < 0:
        raise UsageUnavailable("생성 API 토큰 사용량이 올바르지 않습니다.")
    total = value.get("total_tokens", inputs + outputs)
    if type(total) is not int or total != inputs + outputs:
        raise UsageUnavailable("생성 API 총 토큰 사용량이 일치하지 않습니다.")
    counter.generation_calls += 1
    counter.input_tokens += inputs
    counter.output_tokens += outputs


def record_embedding(requested: str, reported: object) -> None:
    active = _active.get()
    if active is None:
        return
    counter, _, expected = active
    if requested != expected or reported != expected:
        raise UnexpectedProviderModel("임베딩 API 응답에서 채점 모델을 확인할 수 없습니다.")
    counter.embedding_calls += 1
