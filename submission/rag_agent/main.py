"""Team Agent API 서버 (Portal 공지 621, 규격 v1).

실행: python -m uvicorn rag_agent.main:app --host 0.0.0.0 --port 8001
"""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import auth
from .agent import answer_question
from .config import AGENT_MODE, INVOKE_TIME_BUDGET_SEC, LOG_DIR, current_settings
from .response import finalize_response
from .retrieval import get_index
from .tokenize_ko import tokenize

KST = timezone(timedelta(hours=9))

@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 첫 질문이 느려지지 않게 색인·형태소 분석기를 서버 시작 때 미리 올린다.
    get_index()
    tokenize("워밍업")
    yield


# 다른 주소로 리다이렉트하면 형식 오류라서 슬래시 자동 리다이렉트를 끈다.
app = FastAPI(title="Brother RAG Agent", redirect_slashes=False, lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    # LLM 을 부르지 않고 바로 답한다 (10초 안에 200 + {"status": "ok"}). /health 에는 인증을 걸지 않는다 (규격).
    return {"status": "ok", "mode": AGENT_MODE, "auth": auth.mode(), "settings": current_settings()}


@app.post("/agent/invoke")
async def invoke(request: Request) -> JSONResponse:
    started = time.perf_counter()

    # API 키(Bearer)를 켠 경우에만 검사한다. 키 파일이 없으면 그대로 통과 (Portal "인증 없음").
    if not auth.is_authorized(request.headers.get("authorization")):
        _write_log(
            {
                "ts": datetime.now(KST).isoformat(timespec="seconds"),
                "status": "unauthorized",
                "auth": auth.mode(),
                "latency_ms": round((time.perf_counter() - started) * 1000),
            }
        )
        return JSONResponse(
            {"detail": "API 키가 없거나 맞지 않습니다."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 본문이 이상해도 422 를 내지 않는다 (4xx 는 형식 오류 0점). 모르는 필드는 무시.
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    question = body.get("question") if isinstance(body.get("question"), str) else ""
    request_id = body.get("request_id") if isinstance(body.get("request_id"), str) else None

    status, meta, raw = "ok", {}, None
    try:
        raw = await asyncio.wait_for(
            run_in_threadpool(answer_question, question), timeout=INVOKE_TIME_BUDGET_SEC
        )
        if isinstance(raw, dict):
            meta = raw.pop("meta", {}) or {}
    except asyncio.TimeoutError:
        status = "timeout"
    except Exception as exc:  # 내부 오류도 200 + 거부 답변으로 돌려준다
        status = "error"
        meta = {"error": f"{type(exc).__name__}: {exc}"[:500]}

    response = finalize_response(raw)
    latency_ms = round((time.perf_counter() - started) * 1000)
    _write_log(
        {
            "ts": datetime.now(KST).isoformat(timespec="seconds"),
            "request_id": request_id,
            "question": question,
            "status": status,
            "latency_ms": latency_ms,
            "abstained": response["abstained"],
            "evidence": [[e["document_id"], e["pdf_page"]] for e in response["evidence"]],
            "retrieved_chunk_ids": response["retrieved_chunk_ids"],
            "answer": response["answer"],
            "usage": response["usage"],
            "meta": meta,
        }
    )
    return JSONResponse(response)


def _write_log(record: dict) -> None:
    """요청마다 logs/invoke-YYYYMMDD.jsonl 에 한 줄씩 남긴다. 실패해도 응답에는 영향 없음."""
    try:
        LOG_DIR.mkdir(exist_ok=True)
        path = LOG_DIR / f"invoke-{datetime.now(KST):%Y%m%d}.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass
