"""Official v2 Runner protocol, independent of browser sessions."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import time

import httpx
from anyio.to_thread import run_sync
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from app.api.auth import bearer_token
from app.submission import runner

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


def _invalid_constant(_value: str) -> None:
    raise ValueError("invalid JSON constant")


async def _question(request: Request) -> str:
    buffer = bytearray()
    async for chunk in request.stream():
        if len(buffer) + len(chunk) > runner.MAX_JSON_BYTES:
            raise HTTPException(413, "요청 본문은 64KB 이하여야 합니다.")
        buffer.extend(chunk)
    try:
        payload = json.loads(buffer.decode("utf-8"), parse_constant=_invalid_constant)
        question = payload.get("question") if isinstance(payload, dict) else None
        if isinstance(question, str) and question.strip():
            question.encode("utf-8")  # JSON can contain unpaired escaped surrogates.
            return question.strip()
    except (ValueError, RecursionError):
        raise HTTPException(400, "UTF-8 JSON 본문이 필요합니다.") from None
    raise HTTPException(400, "question은 비어 있지 않은 문자열이어야 합니다.")


def _json_response(payload: dict) -> JSONResponse:
    response = JSONResponse(payload, headers={"Cache-Control": "no-store"})
    while len(response.body) > runner.MAX_JSON_BYTES and payload["retrieved_chunk_ids"]:
        payload["retrieved_chunk_ids"].pop()
        response = JSONResponse(payload, headers={"Cache-Control": "no-store"})
    if len(response.body) > runner.MAX_JSON_BYTES:
        raise ValueError("Runner response exceeds the size limit")
    return response


@router.post("/agent/invoke")
async def invoke(request: Request) -> JSONResponse:
    deadline = time.monotonic() + runner.RUNNER_TIMEOUT_SECONDS
    expected = os.getenv("RAG_RUNNER_BEARER_TOKEN", "").strip()
    if expected and not hmac.compare_digest((bearer_token(request) or "").encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(401, "Runner 인증이 필요합니다.", headers={"WWW-Authenticate": "Bearer"})
    try:
        async with asyncio.timeout(runner.RUNNER_TIMEOUT_SECONDS):
            question = await _question(request)
            state = request.app.state
            deployed_commit = (state.submission_commit_sha or "") if hasattr(state, "submission_commit_sha") else None
            payload = await run_sync(runner.invoke, question, deadline, deployed_commit, abandon_on_cancel=True)
            return _json_response(payload)
    except HTTPException:
        raise
    except runner.RunnerUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "채점 요청 처리 시간이 초과되었습니다.") from None
    except Exception as exc:  # noqa: BLE001 - do not expose arbitrary provider or pipeline details
        logger.warning("Runner invocation failed: %s", type(exc).__name__)
        raise HTTPException(502, "채점 요청을 완료하지 못했습니다.") from None
