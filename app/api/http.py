"""HTTP 요청을 다루는 작은 도구 (웹 API·Runner·lab 클라이언트가 함께 쓴다)."""
from __future__ import annotations

from urllib.parse import SplitResult, urlsplit

from starlette.requests import Request

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def secure_url(value: str) -> SplitResult | None:
    """HTTPS 주소(루프백은 HTTP 도 허용)이면 나눈 결과, 아니면 None. 사용자 정보·쿼리·프래그먼트가 있어도 None.
    경로는 부르는 쪽에서 확인한다."""
    parts = urlsplit(value)
    loopback = parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS
    if ((parts.scheme != "https" and not loopback) or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment):
        return None
    return parts


async def read_body(request: Request, limit: int) -> bytes | None:
    """요청 본문을 limit 바이트까지만 읽는다. 더 길면 끝까지 읽지 않고 None."""
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            return None
        body.extend(chunk)
    return bytes(body)
