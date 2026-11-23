"""외부 HTTP API 호출 공통 처리 (OpenAI 호환 API 등)."""
from __future__ import annotations

import time
from typing import Any

import httpx

from app.cancellation import checkpoint

RETRY_STATUSES = frozenset({429, 500, 502, 503})


def post_with_retry(url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: float,
                    attempts: int = 4) -> httpx.Response:
    """일시적 오류(429·5xx)면 1, 2, 4… 초 쉬고 다시 보낸다. 마지막 응답은 상태와 관계없이 돌려준다."""
    for attempt in range(attempts):
        checkpoint()
        response = httpx.post(url, json=json, headers=headers, timeout=timeout)
        checkpoint()
        if response.status_code not in RETRY_STATUSES or attempt == attempts - 1:
            return response
        time.sleep(2 ** attempt)
    raise AssertionError("unreachable")
