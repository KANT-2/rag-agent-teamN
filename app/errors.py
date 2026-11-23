"""여러 계층이 함께 쓰는 예외."""
from __future__ import annotations

from typing import Any


class Conflict(ValueError):
    """다른 실행·다른 탭과 겹쳐 지금은 할 수 없는 요청 (API 에서 HTTP 409).
    details 는 오류 응답에 detail 과 나란히 들어간다 (예: current=지금 서버에 저장된 내용)."""

    def __init__(self, message: str, **details: Any):
        super().__init__(message)
        self.details = details
