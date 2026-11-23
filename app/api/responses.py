"""HTTP 응답과 캐시 검증 헤더."""
from __future__ import annotations

from hashlib import sha256

from fastapi import Request, Response


def pdf_image_response(request: Request, image: bytes) -> Response:
    etag = f'"{sha256(image).hexdigest()}"'
    headers = {"Cache-Control": "private, no-cache", "ETag": etag}
    matching = {tag.strip().removeprefix("W/") for tag in request.headers.get("If-None-Match", "").split(",")}
    if etag in matching or "*" in matching:
        return Response(status_code=304, headers=headers)
    return Response(image, media_type="image/png", headers=headers)
