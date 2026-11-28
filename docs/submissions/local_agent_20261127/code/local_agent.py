"""11/25 제출용 로컬 Agent: 900자 + 모델명 색인 + bge-m3 재정렬(문맥 4개) = rb4 설정 그대로.
랩 제출 라우트(app/api/routes/submission_runner.py)와 같은 규격: GET /health, POST /agent/invoke {question}
응답 형식·거절 판단은 랩의 runner._response 를 그대로 쓴다. 사용량은 랩과 같은 collect_usage.
실패는 숨기지 않고 5xx 로 돌려주며, 시각·요청 ID·오류 종류를 로컬 로그에 남긴다 (공용 API 공지).
접속은 교실망(10.2.160.*)과 이 PC 에서만 받는다.
실행: LAB_REPO='C:\\dev\\rag-agent-teamN-latest' LAB_WORK=labdata_latest python local_agent.py
"""
import json
import os
import re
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
from app.submission import runner, selection

# 랩 selection.OFFICIAL_DOCUMENTS 에는 사용설명서 2종만 있어 빠른 설정 가이드(QSG) 인용이 근거에서 버려지고,
# QSG만 인용한 정답이 근거 0개로 자동 거절된다(11/26 확인). 이 프로세스에서만 공식 자료 4종(공지 BROTHER10-PUBLIC-v2)으로 맞춘다.
# AI가 인용하고 인용 검증을 통과한 근거만 남기는 규칙은 그대로다(근거를 임의로 붙이지 않음).
_EXTRA_DOCS = (
    selection.OfficialDocument("QSG-INKJET-CVT830", "QSG-INKJET-CVT830.pdf", (),
                               "9c48b9b77861f38384c260dc3156bbc616ab35d113d21de8aad74b7b90891c10", 7),
    selection.OfficialDocument("QSG-LASER-CVL2480", "QSG-LASER-CVL2480.pdf", (),
                               "46ae3f930e39901434c11ebaf7dd18d31102f2bff567b783cf2aa074eb1ee43b", 2),
    # Day-5 공개 자료 v3 브로슈어 2종 (공지 SHA256 확인함). v2 색인에는 없으니 v2 로 돌릴 때는 인용될 일이 없다.
    selection.OfficialDocument("BRO-INKJET-T830", "BRO-INKJET-T830.pdf", (),
                               "9e91abc9a92ca6fa0e7ff5178b2228d5fa931732b4cde043a616051524f7adad", 8),
    selection.OfficialDocument("BRO-LASER-L2805", "BRO-LASER-L2805.pdf", (),
                               "74f6a2f8f628ae346593f52b6d330a0cba95e2f8f9f4edc53d5f2c27e9988949", 6),
)
selection.OFFICIAL_DOCUMENTS = tuple(selection.OFFICIAL_DOCUMENTS) + tuple(
    d for d in _EXTRA_DOCS if d.document_id not in {x.document_id for x in selection.OFFICIAL_DOCUMENTS})

DATASET = os.environ.get("AGENT_DATASET", "v2")  # v2 = 11/25 우승 설정 그대로 (기본) / v3 = 브로슈어 2종 추가 (Day-5용)
if DATASET == "v3":
    import bro_cfg
    PDFS = bro_cfg.pdfs_v3()
    CFG = bro_cfg.cfg_v3(bypass=True)
else:
    PDFS = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    CFG = rerank_probe.cfg_for(900, 4, rerank_probe.MODELS["bge-m3"], bypass=True, models_idx=True)
BUILT = gen_mix.build_index(CFG, "compare", pdfs=PDFS, openai_api_key=KEY)
IV = BUILT.index_version
# N3 사양 표 각주 붙이기 (11/26 채택, 형준 결정). 재정렬 뒤 post 단계라 검색 순위·최종 4개·색인은 그대로, 문맥 글에 각주만 붙는다.
# 새 질문 시험: 손해 0·이득 1문항·토큰 +4.7% (n3_new_pair.py). 끄려면 AGENT_N3=0.
N3 = os.environ.get("AGENT_N3", "0") == "1"
if N3:
    import n3_footnote  # noqa: F401  spec_footnote 연산자 등록
    _d = CFG.model_dump(mode="json")
    _d["post"] = list(_d.get("post") or []) + [{"op": "spec_footnote", "params": {}}]
    CFG = type(CFG).model_validate(_d)
# N3c ADF 적용 모델 명시 (11/26 채택, 형준 결정). ADF 행·'ADF 모델에만 해당' 각주에 설명서 원문의 ADF 모델 목록을 붙인다.
# 짝 비교: ADF 전제 오류 0→4/6, 다른 전제 오류 +2, 손해 0, 토큰 +1.6% (premise_pair.py). 끄려면 AGENT_N3C=0.
N3C = os.environ.get("AGENT_N3C", "0") == "1"
if N3C:
    import premise_fix  # noqa: F401  adf_scope 연산자 등록
    _d = CFG.model_dump(mode="json")
    _d["post"] = list(_d.get("post") or []) + [{"op": "adf_scope", "params": {}}]
    CFG = type(CFG).model_validate(_d)
# N5 연결·이어짐 보강 (11/27 시험 중, 짝 비교 n5_pair.py 결과로 채택 여부 결정). 기본 꺼짐, 켜려면 AGENT_N5=1.
# 2차 판(짝 비교 통과): 연결 절·같은 절 다음 조각 중 재정렬 점수가 최종 4번째 - 0.1 이상인 것 최대 1개, 질문 모델이 없는 모델 묶음 조각 제외.
# 재정렬 바로 뒤에 넣어 붙인 조각에도 N3·N3c 가 적용되게 한다. 문맥 top_k 4→5, 토큰 예산 +700.
N5 = os.environ.get("AGENT_N5", "0") == "1"
if N5:
    import n5_links
    # AGENT_KEEP: 재정렬 상위 몇 개를 문맥으로 (기본 4). 11/27 #75 진단에서 필요한 조각이 5~6위인 문항이 있어 6 시험.
    CFG = n5_links.cfg_n5(CFG, max_add=1, margin=0.1, keep=int(os.environ.get("AGENT_KEEP", "4")))
# A2 절차 분기 연결 (11/27 검증 통과, private_day1/proc_link/criteria.md 'A2'). N5 바로 뒤에 proc_link(after_link) 를 넣어
# 재정렬 상위 6 조각이 속한 절차에서 질문 모델 분기 조각을 최대 4개 더 붙인다(다른 모델 분기는 안 붙임). 문맥 top_k +4, 토큰 예산 +2800.
# 짝 비교: 새 절차 15 점수 5.5→7.5, 보호 21.0→22.5, 거절 7→6, 응답당 토큰 +18%. N5 가 켜져 있을 때만 의미 있음. 켜려면 AGENT_PROC=1.
if os.environ.get("AGENT_PROC", "0") == "1":
    if not N5:
        raise SystemExit("AGENT_PROC=1 은 AGENT_N5=1 과 함께 써야 합니다 (A2 는 N5 뒤에 붙는 단계).")
    import proc_link
    CFG = proc_link.cfg_proc2(CFG, keep=int(os.environ.get("AGENT_KEEP", "4")), max_add=4)
# AGENT_MAXOUT: 생성 출력 한도 (기본 = 설정값 800). 11/27 토큰 진단: 800 이면 추론이 한도를 넘겨 본문이 비고
# 추론 없이 같은 입력을 한 번 더 보내는 재시도가 문맥 6 에서 60응답 중 19개(토큰의 50%). 1600 시험: 재호출 0, 토큰 −21%, 정확도 동일.
if os.environ.get("AGENT_MAXOUT"):
    _d = CFG.model_dump(mode="json")
    _d["generation"]["params"]["max_output_tokens"] = int(os.environ["AGENT_MAXOUT"])
    CFG = type(CFG).model_validate(_d)
# AGENT_NO_TEMP=1: temperature 를 지원하지 않는 것으로 확인된 모델에 한해 처음부터 보내지 않는다 (11/27).
# 지금은 매 요청이 temperature 0 을 보냈다가 400 거부 → 빼고 다시 보냄(랩 provider). 실제로 처리된 요청은 원래도 temperature 없음
# → 답·토큰은 같고 HTTP 왕복 1번만 준다. 다른 모델 설정은 건드리지 않는다.
NO_TEMP_MODELS = frozenset({"gpt-6-luna"})
if os.environ.get("AGENT_NO_TEMP") == "1" and CFG.generation.params.get("model") in NO_TEMP_MODELS:
    _d = CFG.model_dump(mode="json")
    _d["generation"]["params"]["temperature"] = None
    CFG = type(CFG).model_validate(_d)
MODEL = CFG.generation.params["model"]
EMB =next(i.embedder.params["model"] for i in CFG.indexes if i.embedder)
LOCK = threading.Lock()
LOG = CMP / "private_day2" / f"local_agent_log{os.environ.get('AGENT_LOG_TAG', '')}.jsonl"  # 시험 서버는 AGENT_LOG_TAG 로 기록을 따로 둔다
ALLOW = ("10.2.160.", "127.0.0.1")
print(f"[준비] 자료 {DATASET} | 색인 {IV} 조각 {BUILT.chunk_count}개 | 생성 {MODEL} (출력 한도 {CFG.generation.params.get('max_output_tokens')}, temperature {CFG.generation.params.get('temperature')}) | 임베딩 {EMB} | 후처리 {[s.op for s in CFG.post]}", flush=True)

# 재정렬 모델 미리 불러오기 (11/26 측정: 처음 부를 때 7.8초가 첫 질문에 얹힘). 답·점수에는 영향 없음, 시간만 줄인다.
_t = time.perf_counter()
for _s in CFG.post:
    if _s.op == "rerank":
        from app.core.reranking.cross_encoder import load_model
        load_model(_s.params["model"])
print(f"[예열] 재정렬 모델 {time.perf_counter() - _t:.1f}초", flush=True)

# 호출별 기록 (11/27): 랩 provider 는 한 요청 안의 호출(추론 넘침 재시도 포함) usage 를 더해 돌려주고, 공급자의 종료 사유는
# 남기지 않는다. 생성 API 호출마다 공급자 원본 값(종료 사유·usage·추론 토큰·본문 비었는지·추론 설정)을 모아 로컬 답 기록에만 남긴다.
# 응답·채점·사용량 보고에는 영향 없음 (요청은 LOCK 으로 한 번에 하나라 전역 목록으로 충분).
from app.core.generation import providers as _providers

_CALLS: list[dict] = []
_orig_completion = _providers.OpenAIProvider._completion


def _recording_completion(self, body, notes):
    n0 = len(notes)
    data = _orig_completion(self, body, notes)
    try:
        ch = (data.get("choices") or [{}])[0]
        u = data.get("usage") or {}
        _CALLS.append({"model": data.get("model"), "max_completion_tokens": body.get("max_completion_tokens"),
                       "reasoning_effort": body.get("reasoning_effort", "기본"), "temperature_sent": "temperature" in body,
                       "temperature_rejected": any("temperature" in x for x in notes[n0:]),
                       "finish_reason": ch.get("finish_reason"), "content_empty": not ((ch.get("message") or {}).get("content") or "").strip(),
                       "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                       "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens")})
    except Exception:  # noqa: BLE001 - 기록 실패가 응답을 막지 않게
        pass
    return data


_providers.OpenAIProvider._completion = _recording_completion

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


def page_ids(result: dict) -> list[str]:
    """retrieved_chunk_ids 를 '문서ID#p<PDF쪽>#<순번>' 으로 (채점기가 쪽을 읽어 Hit@5 를 매김).
    검색 순서·개수는 랩 runner 와 같다(chunk_id 기준 중복 제거, 최대 20). 여러 쪽 조각은 첫 쪽. 답·근거에는 영향 없음."""
    out, seen, seq = [], set(), {}
    for hit in result.get("retrieval", []):
        if hit["chunk_id"] in seen:
            continue
        seen.add(hit["chunk_id"])
        doc = hit.get("document_id") or ""
        pages = hit.get("pdf_pages") or [hit.get("pdf_page")]
        page = pages[0] if pages and isinstance(pages[0], int) else 0
        n = seq[(doc, page)] = seq.get((doc, page), 0) + 1
        out.append(f"{doc}#p{page}#{n:02d}")
        if len(out) == runner.MAX_RETRIEVED_IDS:
            break
    return out


TARGET_MODELS = frozenset({"DCP-T530DW", "DCP-T730DW", "DCP-T830DW", "DCP-T835DW", "MFC-T930DW",
                           "HL-L2464DW", "DCP-L2605DW", "DCP-L2640DW", "MFC-L2805DW", "MFC-L2885DW"})


_KNOWN_MODELS: frozenset | None = None


def known_models() -> frozenset:
    """공식 자료(PDFS) 본문에 한 번이라도 나오는 모델 코드. 형제 모델(설명서에 있지만 대상 10종 아님)도 들어간다."""
    global _KNOWN_MODELS
    if _KNOWN_MODELS is None:
        import pymupdf
        found = set()
        for pdf in PDFS:
            with pymupdf.open(pdf) as doc:
                for page in doc:
                    found.update(m.upper() for m in _MODEL.findall(page.get_text()))
        _KNOWN_MODELS = frozenset(found)
    return _KNOWN_MODELS


def out_of_scope(q: str) -> bool:
    """질문이 적은 모델 코드가 대상 10종도 아니고 공식 자료 어디에도 없는 모델뿐이면 True (11/26 추가).
    대상 모델이 하나라도 있거나(비교 질문 등), 설명서에 나오는 형제 모델이면 평소대로 처리한다(그런 질문의 정답 기준이 확인되지 않음).
    모델 코드를 못 읽으면(띄어쓰기 등) 역시 평소대로."""
    codes = {m.upper() for m in _MODEL.findall(q or "")}
    return bool(codes) and not (codes & TARGET_MODELS) and not (codes & known_models())


def _out_of_scope_payload() -> dict:
    """AI·임베딩을 부르지 않은 거절 응답. 토큰은 실제로 0이다."""
    return {"answer": runner.ABSTAIN_ANSWER, "evidence": [], "abstained": True, "retrieved_chunk_ids": [],
            "usage": {"model": MODEL, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
                      "embedding_model": EMB, "cache_hit": False}}


# 기본 꺼짐(켜는 건 형준 결정). 11/26 시험: 공식·개발·연습·브로슈어 질문 201개 중 공식 문항은 하나도 안 걸림.
# 자료에 없는 가짜 모델 질문 4개는 장치 없이 3개를 "다른 모델용 안내"라고 답함(거절 아님) → 켜면 4개 모두 0토큰 거절.
SCOPE_GUARD = os.environ.get("AGENT_SCOPE_GUARD") == "1"
# R-min (11/27, 기본 꺼짐: AGENT_RMIN=1 로 켬). '근거 부족'으로 답 전체를 거절한 응답 중, 질문 항목 일부만 '없음'인 답을 살린다.
# 자체·새 질문·오늘 #75 세 세트에서 거짓 살림 0 (private_day1/rmin/criteria.md). 규칙은 rmin_live.py.
RMIN = os.environ.get("AGENT_RMIN") == "1"
if RMIN:
    import rmin_live
    print("[R-min] 켜짐: 근거 부족 통째 거절 중 일부 항목만 없음인 답을 살림 (추가 호출 토큰은 usage 에 합산)", flush=True)


def _run(q: str) -> dict:
    if SCOPE_GUARD and out_of_scope(q):
        payload = _out_of_scope_payload()
        _answer_log(q, payload, "(대상 10종 밖 모델만 물음 → AI 호출 없이 거절)")
        return payload
    if not LOCK.acquire(timeout=40):
        raise TimeoutError("앞선 요청 처리 대기 시간 초과")
    try:
        _CALLS.clear()
        rmin = None
        with collect_usage(MODEL, EMB) as usage:
            result = gen_mix.run_query(q, CFG, IV, "local-agent", openai_api_key=KEY, include_context=True, propagate_errors=True)
            if result.get("error"):
                raise RuntimeError(str(result["error"])[:300])
            payload = runner._response(result, usage, MODEL, EMB)
            cand = partial_candidate(result, payload)  # 통째 거절 완화안이 보냈을 답 (시험 기록용, PARTIAL=1 일 때만 실제로 보냄)
            if RMIN and cand and cand["evidence"]:
                # R-min 의 추가 호출도 같은 collect_usage 안에서 해 응답 usage 에 합산된다 (토큰 규칙: 요청당 모든 LLM 호출 합).
                # 호출이 실패하면 지금처럼 거절을 유지한다 (사용량은 실제로 쓴 만큼 남음).
                try:
                    rmin = rmin_live.judge(q, cand["raw_labeled"], KEY, MODEL)
                except Exception as exc:  # noqa: BLE001
                    rmin = {"keep": False, "why": f"호출 실패 {type(exc).__name__}", "detail": str(exc)[:200]}
                cand["rmin"] = rmin
        payload = runner._response(result, usage, MODEL, EMB)  # R-min 호출까지 더한 사용량으로 다시 만든다
        payload["retrieved_chunk_ids"] = page_ids(result)
        if cand and cand["r2"] and PARTIAL:
            payload.update(answer=cand["answer"], evidence=cand["evidence"], abstained=False)
        if rmin and rmin.get("keep"):
            payload.update(answer=cand["answer"], evidence=cand["evidence"], abstained=False)
        original = None
        if not payload["abstained"] and (only_no_info(payload["answer"]) or (RABS and all_gap(payload["answer"]))):
            original = payload["answer"]
            payload.update(answer=runner.ABSTAIN_ANSWER, evidence=[], abstained=True)
        _answer_log(q, payload, original, cand, list(_CALLS))
        return payload
    finally:
        LOCK.release()


# 거절 표시 보정 R-ABS (11/27, 기본 꺼짐: AGENT_RABS=1 로 켬). 답의 모든 문장·번호 항목이 '자료 부재' 진술이면 거절로 표시한다.
# only_no_info 와 달리 숫자 유무를 보지 않는다(관련 사실의 숫자를 곁들인 '없음' 답도 거절). 저장 응답 재계산(새 생성 없음):
# 요구 목록 실험의 답 없는 질문 False Answer 2→0, 점수 떨어진 응답 0. 저장된 답한 응답 222개 중 바뀌는 것은 1개(답 없는 문항의 '없음' 답).
RABS = os.environ.get("AGENT_RABS") == "1"
_GAPX = re.compile(r"(확인되지 않|나와 있지 않|설명되어 있지 않|기재되어 있지 않|명시되어 있지 않|안내되어 있지 않|포함되어 있지 않|언급되어 있지 않|적혀 있지 않|"
                   r"찾을 수 없|확인할 수 없|알 수 없|판단할 수 없|계산할 수 없|산출할 수 없|정보가 없|정보는 없)")


def all_gap(answer: str) -> bool:
    units = [u.strip(" -*") for u in re.split(r"(?<=[.다])\s+|\n+|(?=\s\d+\.\s)", answer or "") if len(u.strip(" -*")) >= 4]
    return bool(units) and all(_GAPX.search(u) for u in units)


# 통째 거절 완화 (11/27 시험, 기본 꺼짐: AGENT_PARTIAL=1 로 켬).
# 랩 runner 는 답 어디에든 '[근거 부족]'·'확인할 수 없' 이 있으면 답 전체를 거절 문구로 바꾸고 근거를 지운다.
# #75 추적: 여러 부분을 맞게 답하고 한 부분만 '확인할 수 없' 이라 쓴 답이 통째로 버려짐(Day-5 는 사실 단위 채점이라 손해).
# 완화: 인용 검증 상태가 '근거 부족'일 때만, '없음'류 문장을 뺀 실제 내용 문장이 2개 이상이고 근거가 남으면 표시를 떼고 답으로 보낸다.
# 그 밖(내용 1문장 이하, 근거 0, 인용·쪽·모델 불일치)은 지금처럼 거절 → 답 없는 질문의 '없다' 설명은 계속 거절로 남는다.
PARTIAL = os.environ.get("AGENT_PARTIAL") == "1"
_GAP = re.compile(r"(나와 있지 않|찾을 수 없|확인할 수 없|명시되어 있지 않|기재되어 있지 않|안내되어 있지 않|포함되어 있지 않|"
                  r"판단할 수 없|단정할 수 없|알 수 없|계산할 수 없|산출할 수 없|근거 부족|제공된 (근거|내용|설명서)에는)")


def partial_candidate(result: dict, payload: dict) -> dict | None:
    """랩이 '근거 부족'으로 통째 거절한 응답이면 원본(인용 표시 포함)·인용 검증·두 완화 규칙의 판단을 돌려준다 (기록용).
    R1(문장 수): '없음'류를 뺀 내용 문장 2개 이상 + 근거 남음.
    R2(주장–근거 연결, 11/27 검토 의견 반영): 유효 인용(문맥에 있고 질문 모델에 적용되며 공식 문서 쪽으로 이어지는 조각)의
        라벨이 붙은 내용 문장이 1개 이상. 그런 문장만 근거가 있는 주장으로 본다.
    실제로 보내는 답은 AGENT_PARTIAL=1 일 때 R2 만 쓴다."""
    v = result.get("validation") or {}
    if not payload.get("abstained") or v.get("declared_insufficient") is not True or v.get("status") != "insufficient_evidence":
        return None
    from app.core.validation.citations import LABEL_RE
    raw_labeled = (result.get("generation") or {}).get("answer") or ""
    evidence = runner._evidence(result)
    ctx = {c["chunk_id"]: c for c in result.get("context", [])}
    ev_pages = {(e["document_id"], e["pdf_page"]) for e in evidence}
    good_chunks = set()
    for c in v.get("citations") or []:
        cx = ctx.get(c.get("chunk_id"))
        if not (c.get("exists_in_context") and c.get("model_applicable") is not False and cx):
            continue
        if (selection.official_document_id(cx["source_file"]), c.get("pdf_page")) in ev_pages:
            good_chunks.add(c["chunk_id"])
    good_labels = {lab for lab, cid in (result.get("labels") or {}).items() if cid in good_chunks}
    sents = [s.strip() for s in re.split(r"(?<=[.다\]])\s+|\n+", re.sub(r"\[근거 부족\]\s*", "", raw_labeled)) if len(s.strip()) >= 8]
    content = [s for s in sents if not _GAP.search(LABEL_RE.sub("", s))]
    linked = [s for s in content if set(LABEL_RE.findall(s)) & good_labels]
    clean = re.sub(r"\[근거 부족\]\s*", "", LABEL_RE.sub("", raw_labeled)).strip()[:runner.MAX_ANSWER_LENGTH]
    return {"answer": clean, "evidence": evidence, "raw_labeled": raw_labeled,
            "citations": [{k: c.get(k) for k in ("chunk_id", "pdf_page", "exists_in_context", "model_applicable")} for c in v.get("citations") or []],
            "labels": result.get("labels") or {}, "good_labels": sorted(good_labels),
            "content_sentences": len(content), "linked_sentences": len(linked),
            "r1": bool(len(content) >= 2 and evidence), "r2": bool(linked and evidence)}


_NOINFO = re.compile(r"(나와 있지 않|찾을 수 없|확인할 수 없|명시되어 있지 않|기재되어 있지 않|안내되어 있지 않|포함되어 있지 않)")
_MODEL = re.compile(r"(?:DCP|MFC|HL)-[A-Z]?\d+[A-Z]*", re.I)


def only_no_info(answer: str) -> bool:
    """답 전체가 '설명서에 없음' 진술뿐인지 (11/26 추가). 모든 문장이 없음 표현이고, 모델명 밖 숫자가 하나도 없으면 True.
    AI가 이미 '없다'고 답했는데 [근거 부족] 표시를 안 붙여 일반 답으로 나가던 경우를 거절로 바르게 표시한다.
    사실(숫자)을 하나라도 함께 쓴 답은 건드리지 않는다. 저장된 응답 시험: 걸린 12건 모두 원래 0점, 답 없는 문항 7건 정답으로."""
    sents = [x for x in re.split(r"(?<=[.다])\s+|\n+", (answer or "").strip()) if x.strip()]
    return bool(sents) and all(_NOINFO.search(x) for x in sents) and not re.findall(r"\d", _MODEL.sub("", answer))


def _answer_log(q: str, payload: dict, original: str | None = None, cand: dict | None = None, calls: list | None = None) -> None:
    """이의 제기 때 낼 수 있게 질문·보낸 응답 전체를 로컬에만 남긴다 (평가 질문 포함 → 어디에도 올리지 않음)."""
    day = datetime.now().strftime("%Y%m%d")
    path = CMP / "private_agent_logs" / f"answers_{day}{os.environ.get('AGENT_LOG_TAG', '')}.jsonl"
    path.parent.mkdir(exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time": datetime.now(timezone.utc).isoformat(), "question": q, "response": payload,
                            **({"abstain_rule_original_answer": original} if original else {}),
                            **({"partial_candidate": cand} if cand else {}),
                            **({"calls": calls} if calls else {})}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    if SCOPE_GUARD:
        _t = time.perf_counter()
        print(f"[예열] 공식 자료 모델 코드 {len(known_models())}개 {time.perf_counter() - _t:.1f}초", flush=True)
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("AGENT_PORT", "8001")), log_level="warning")
