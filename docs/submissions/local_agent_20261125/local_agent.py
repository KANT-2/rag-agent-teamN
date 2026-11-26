"""11/25 제출용 로컬 Agent: 900자 + 모델명 색인 + bge-m3 재정렬(문맥 4개) = rb4 설정 그대로.
랩 제출 라우트(app/api/routes/submission_runner.py)와 같은 규격: GET /health, POST /agent/invoke {question}
응답 형식·거절 판단은 랩의 runner._response 를 그대로 쓴다. 사용량은 랩과 같은 collect_usage.
실패는 숨기지 않고 5xx 로 돌려주며, 시각·요청 ID·오류 종류를 로컬 로그에 남긴다 (공용 API 공지).
접속은 교실망(10.2.160.*)과 이 PC 에서만 받는다.
실행: LAB_REPO='C:\\dev\\rag-agent-teamN-latest' LAB_WORK=labdata_latest python local_agent.py
"""
import json
import threading
import time
import uuid
from datetime import datetime, timezone

import gen_mix
import gen_mix4
import rerank_probe
from gen_mix import CMP, KEY, WORK

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.observability.provider_usage import collect_usage
from app.submission import runner

PDFS = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
CFG = rerank_probe.cfg_for(900, 4, rerank_probe.MODELS["bge-m3"], bypass=True, models_idx=True)
BUILT = gen_mix.build_index(CFG, "compare", pdfs=PDFS, openai_api_key=KEY)
IV = BUILT.index_version
MODEL = CFG.generation.params["model"]
EMB = next(i.embedder.params["model"] for i in CFG.indexes if i.embedder)
LOCK = threading.Lock()
LOG = CMP / "private_day2" / "local_agent_log.jsonl"
ALLOW = ("10.2.160.", "127.0.0.1")
print(f"[준비] 색인 {IV} 조각 {BUILT.chunk_count}개 | 생성 {MODEL} | 임베딩 {EMB}", flush=True)

app = FastAPI()


def _log(**kw):
    kw["time"] = datetime.now(timezone.utc).isoformat()
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(kw, ensure_ascii=False) + "\n")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/agent/invoke")
async def invoke(request: Request):
    rid = uuid.uuid4().hex[:12]
    host = request.client.host if request.client else ""
    if not host.startswith(ALLOW):
        _log(rid=rid, host=host, status=403)
        raise HTTPException(403, "허용되지 않은 주소입니다.")
    try:
        body = json.loads((await request.body()).decode("utf-8"))
        q = body.get("question") if isinstance(body, dict) else None
        if not isinstance(q, str) or not q.strip():
            raise ValueError
        q = q.strip()
    except Exception:  # noqa: BLE001
        _log(rid=rid, host=host, status=400)
        raise HTTPException(400, "question은 비어 있지 않은 문자열이어야 합니다.") from None
    from anyio.to_thread import run_sync
    t0 = time.perf_counter()
    try:
        payload = await run_sync(_run, q)
    except Exception as exc:  # noqa: BLE001 - 실패를 정상 답으로 숨기지 않는다
        _log(rid=rid, host=host, status=502, error=type(exc).__name__, detail=str(exc)[:300], ms=round((time.perf_counter() - t0) * 1000))
        raise HTTPException(502, f"채점 요청을 완료하지 못했습니다. (요청 ID {rid})") from None
    _log(rid=rid, host=host, status=200, ms=round((time.perf_counter() - t0) * 1000), abstained=payload["abstained"],
         tokens=payload["usage"]["total_tokens"], evidence=payload["evidence"])
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


def _run(q: str) -> dict:
    if not LOCK.acquire(timeout=40):
        raise TimeoutError("앞선 요청 처리 대기 시간 초과")
    try:
        with collect_usage(MODEL, EMB) as usage:
            result = gen_mix.run_query(q, CFG, IV, "local-agent", openai_api_key=KEY, include_context=True, propagate_errors=True)
        if result.get("error"):
            raise RuntimeError(str(result["error"])[:300])
        return runner._response(result, usage, MODEL, EMB)
    finally:
        LOCK.release()


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8001, log_level="warning")
