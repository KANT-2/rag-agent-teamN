"""외부 HTTP API 호출 공통 처리 (OpenAI 호환 API 등)."""
from __future__ import annotations

import atexit
import os
import time
from contextlib import contextmanager
from contextvars import ContextVar
from http.cookiejar import CookieJar, DefaultCookiePolicy
from threading import Lock
from typing import Any

import httpx
from app.workers.execution import mark

from app.cancellation import (
    DeadlineExceeded,
    bounded_timeout,
    checkpoint,
    remaining_time,
)

RETRY_STATUSES = frozenset({429, 500, 502, 503})


class ProviderAuthenticationError(RuntimeError):
    """A rejected execution credential cannot be repaired by evaluating more questions."""


_client: httpx.Client | None = None
_client_pid: int | None = None
_client_lock = Lock()
_attempts: ContextVar[list[dict[str, Any]] | None] = ContextVar("http_attempts", default=None)


class _NoCookies(DefaultCookiePolicy):
    """API credentials belong to each request; never carry server cookies to another account."""

    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


def get_http_client() -> httpx.Client:
    """Process-wide, thread-safe connection pool with no persistent request credentials."""
    global _client, _client_pid
    with _client_lock:
        if _client is None or _client.is_closed or _client_pid != os.getpid():
            _client = httpx.Client(cookies=CookieJar(policy=_NoCookies()), follow_redirects=False)
            _client_pid = os.getpid()
        return _client


def close_http_client() -> None:
    global _client, _client_pid
    with _client_lock:
        client, _client = _client, None
        _client_pid = None
    if client is not None:
        client.close()


atexit.register(close_http_client)


def _post(url: str, **kwargs) -> httpx.Response:
    return get_http_client().post(url, **kwargs)


def http_attempts_snapshot(attempts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy only the status/timing fields emitted by the HTTP attempt recorder."""
    fields = ("sequence", "retry_attempt", "status_code", "error_type", "latency_ms")
    return [{field: attempt[field] for field in fields if field in attempt} for attempt in attempts]


@contextmanager
def collect_http_attempts():
    """Record status/timing only; merge nested calls even when they fail."""
    parent = _attempts.get()
    attempts: list[dict[str, Any]] = []
    token = _attempts.set(attempts)
    try:
        yield attempts
    finally:
        _attempts.reset(token)
        if parent is not None:
            for record in http_attempts_snapshot(attempts):
                record["sequence"] = len(parent) + 1
                parent.append(record)


def _record_attempt(attempt: int, started: float, *, status: int | None = None,
                    error: str | None = None) -> None:
    records = _attempts.get()
    if records is not None:
        records.append({"sequence": len(records) + 1, "retry_attempt": attempt + 1,
                        "status_code": status, "error_type": error,
                        "latency_ms": round((time.perf_counter() - started) * 1000, 3)})


def post_with_retry(url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: float,
                    attempts: int = 4) -> httpx.Response:
    """일시적 오류(429·5xx)면 1, 2, 4… 초 쉬고 다시 보낸다. 마지막 응답은 상태와 관계없이 돌려준다."""
    if attempts < 1:
        raise ValueError("attempts must be positive")
    for attempt in range(attempts):
        checkpoint()
        request_timeout = bounded_timeout(timeout)
        started = time.perf_counter()
        # Sticky until the step result is committed. A crash here must not silently incur a second charge.
        mark(external_pending=True)
        try:
            response = _post(url, json=json, headers=headers, timeout=request_timeout)
        except Exception as exc:
            _record_attempt(attempt, started, error=type(exc).__name__)
            raise
        _record_attempt(attempt, started, status=response.status_code)
        checkpoint()
        if response.status_code in (408, 504) and remaining_time() is not None:
            raise DeadlineExceeded("외부 API 응답 시간이 초과되었습니다.")
        if response.status_code not in RETRY_STATUSES or attempt == attempts - 1:
            return response
        time.sleep(bounded_timeout(2 ** attempt))
    raise AssertionError("unreachable")
