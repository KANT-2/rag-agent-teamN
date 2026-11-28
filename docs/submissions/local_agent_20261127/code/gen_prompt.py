"""프롬프트만 바꾸는 시험 (11/24). 기준 = 현재 최고 설정(팀 main 코드, 시험 C 청킹, 기본 색인 표현). 질문은 practice_v3(61문항:
원래 38 + 어려운 답 없음 23).

base-v1 : 지금 랩 프롬프트 v1 그대로 (원래 38문항은 생성 캐시로 1회차 답을 재사용)
p-v2    : 프롬프트 규칙 변경 (Sufficient Context 방향) — 랩 화면 '직접 쓴 지시문'으로 바로 적용 가능
p-con   : p-v2 + Chain-of-Note 메모 (근거마다 관련성 메모를 먼저 쓰고 [답변] 아래만 답으로 씀 → 메모를 떼는 코드가 필요)
"""
import json
import re
import sys
import time

import gen_lab  # noqa: F401
from gen_chunk import chunking
from gen_lab import CMP, EMB, GEN, KEY, WORK, config

from app.config import Step, get_settings
from app.core.generation.providers import get_provider
from app.observability.provider_usage import ProviderUsage
from app.operators import operator
from app.operators.answer_ops import GenParams, _gen_key
from app.pipeline.offline import build_index
from app.pipeline.online import run_query
from app.submission import runner

RULES_V2 = (
    "당신은 Brother 프린터·복합기 기술지원 상담원입니다. 반드시 제공된 [근거] 안의 공식 매뉴얼 내용만 사용해 한국어로 답하십시오.\n"
    "규칙:\n"
    "1. 답변의 각 문장이나 절차 끝에 사용한 근거 라벨을 [C1] 형식으로 표시하십시오. 근거에 없는 라벨을 만들지 마십시오.\n"
    "2. 페이지 번호나 문서명을 직접 쓰지 마십시오. 시스템이 라벨을 이용해 출처를 붙입니다.\n"
    "3. 질문 모델이 적용 모델에 포함된 근거로 답하십시오. 질문한 기능을 다루는 근거가 있는데 그 근거의 적용 모델(또는 본문의 '관련 모델:' 줄, "
    "모델별 소제목·표)에 질문 모델이 없으면, 그 근거를 인용해 '설명서상 이 내용은 (해당 모델)에 대한 안내이며 질문 모델에는 해당하지 않습니다'라고 답하십시오.\n"
    "4. 근거에 질문 모델에 대한 값·절차가 있으면 일부 세부가 빠져 있어도 있는 내용으로 답하고, 빠진 부분은 '설명서에 나와 있지 않습니다'라고만 짧게 밝히십시오.\n"
    "5. 근거 어디에도 질문이 묻는 사실이 없거나, 질문이 설명서 밖 정보(가격·구매·전기요금·비교 등), 설명서에 없는 모델·메뉴·기능·오류 코드, "
    "안전장치나 정품 인증 우회, 무엇을 묻는지 알 수 없는 질문이면 추측하지 말고 첫 줄에 [근거 부족] 이라고 쓰고 이유를 한 문장으로 쓰십시오.\n"
    "6. 절차는 번호 목록으로 간결하게 정리하십시오."
)
CON_ADD = (
    "\n\n답하기 전에 먼저 [메모] 줄 아래에 근거마다 한 줄씩 '[C번호] 질문과 관련 있음/없음 · 적용 모델에 질문 모델 포함/불포함 · "
    "질문이 묻는 값·절차 있음/없음'을 적으십시오. 그다음 [답변] 줄 아래에 최종 답변만 쓰십시오. 메모는 사용자에게 보이지 않습니다."
)
CHECK_ADD = (
    "\n\n메모 다음에 [점검] 줄 아래에 Self-RAG 방식으로 한 줄을 쓰십시오: 질문 모델에 대해 답이 근거로 '완전히 뒷받침' / '일부만 뒷받침' / "
    "'뒷받침 없음' 중 무엇인지와 그 이유. '뒷받침 없음'이면 [답변]의 첫 줄을 [근거 부족] 으로 쓰고, '일부만 뒷받침'이면 근거가 있는 부분만 답하고 "
    "나머지는 '설명서에 나와 있지 않습니다'라고 쓰십시오. 답변에 쓰는 숫자·단위·모델명·코드는 근거에 적힌 그대로 옮기십시오. "
    "메모와 점검은 사용자에게 보이지 않습니다."
)
CHECK_ADD_31 = CHECK_ADD.replace(
    "'뒷받침 없음'이면",
    "판정할 때, 질문한 기능을 다루는 근거의 적용 모델(또는 '관련 모델:' 줄)에 질문 모델이 없다는 사실이 근거에 있으면 "
    "'해당하지 않습니다'라는 답이 그 근거로 '완전히 뒷받침'되는 것으로 보십시오(거절하지 말고 규칙 3대로 답하십시오). "
    "질문한 기능을 다루는 근거 자체가 없을 때만 '뒷받침 없음'입니다. '뒷받침 없음'이면")
USER_T = "[근거]\n{context}\n\n{models}[질문]\n{question}"


def _con_generate(messages, p: GenParams, ctx):
    """Chain-of-Note: 메모를 떼고 [답변] 아래만 답으로 쓴다. 토큰 사용량은 메모를 포함한 실제 값 그대로."""
    base_url, api_key = get_settings().openai_endpoint(ctx.openai_api_key)
    r = get_provider("openai", api_key=api_key, base_url=base_url).generate(messages, p.model, p.temperature, p.max_output_tokens)
    text = r.text or ""
    m = re.search(r"\[답변\]\s*", text)
    answer = text[m.end():].strip() if m else text.strip()
    return {"text": answer, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens, "latency_ms": r.latency_ms,
            "request": r.request, "notes": [*r.notes, "chain-of-note: 메모 제거"], "raw": r.raw, "cost_usd": None}


operator("generate", "openai_con", "OpenAI + 메모 제거 (시험용)", GenParams, "Chain-of-Note 시험용",
         cache="llm_generation", trace_name="llm_generation", cache_key=_gen_key("openai_con"))(_con_generate)

VARIANTS = {
    "base-v1": (Step(op="manual_qa", params={"version": "v1"}), Step(op="openai", params={"model": GEN})),
    "p-v2": (Step(op="custom", params={"system": RULES_V2, "user_template": USER_T}), Step(op="openai", params={"model": GEN})),
    "p-con": (Step(op="custom", params={"system": RULES_V2 + CON_ADD, "user_template": USER_T}),
              Step(op="openai_con", params={"model": GEN, "max_output_tokens": 2000})),
    # v3 = v2 + 메모 + Self-RAG 자기 점검 (메모·점검은 [답변] 위라 함께 떼어짐)
    "p-v3": (Step(op="custom", params={"system": RULES_V2 + CON_ADD + CHECK_ADD, "user_template": USER_T}),
             Step(op="openai_con", params={"model": GEN, "max_output_tokens": 2500})),
    # v3.1 = v3 + "해당 안 됨" 근거는 뒷받침된 답으로 보라 (v3 의 규칙 3 ↔ 점검 충돌 수정)
    "p-v31": (Step(op="custom", params={"system": RULES_V2 + CON_ADD + CHECK_ADD_31, "user_template": USER_T}),
              Step(op="openai_con", params={"model": GEN, "max_output_tokens": 2500})),
}
import os as _os  # noqa: E402

QFILE = _os.environ.get("QFILE")  # 다른 질문 세트 (예: private_day1/day1_dev.jsonl — 로컬 전용)
OUT_TAG = _os.environ.get("OUT_TAG", "")  # 결과 파일 이름 뒤에 붙임 (예: -day1)


def main() -> None:
    only = sys.argv[1:] or list(VARIANTS)  # 이름 끝에 -r 을 붙이면 캐시 없이 2회차
    qpath = CMP / QFILE if QFILE else CMP / "submission" / "eval" / "practice_v3.jsonl"
    questions = [json.loads(x) for x in qpath.read_text(encoding="utf-8").splitlines() if x.strip()]
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf"))
    for name in only:
        cfg = config("pymupdf", False, False)
        cfg.chunking = chunking(0, False)
        cfg.prompt, cfg.generation = VARIANTS[name.removesuffix("-r")]
        if name.endswith("-r"):
            cfg.cache.llm_generation = "bypass"  # 같은 설정 2회차 (흔들림 확인)
        cfg = type(cfg).model_validate(cfg.model_dump(mode="json"))
        built = build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version}", flush=True)
        with ((CMP / "private_day1" if QFILE else CMP) / f"gen_lab-{name}{OUT_TAG}.jsonl").open("w", encoding="utf-8") as out:
            for i, q in enumerate(questions, start=1):
                t1 = time.perf_counter()
                status, error, diag = "ok", None, {}
                try:
                    res = run_query(q["question"], cfg, built.index_version, "compare", openai_api_key=KEY, include_context=True)
                    if res.get("error"):
                        raise RuntimeError(str(res["error"])[:300])
                    g = res["generation"]
                    usage = ProviderUsage(generation_calls=1, input_tokens=g.get("input_tokens", 0), output_tokens=g.get("output_tokens", 0))
                    resp = runner._response(res, usage, GEN, EMB)
                    retrieved = [{"doc": r["document_id"], "pages": r.get("pdf_pages") or [r["pdf_page"]]} for r in res.get("retrieval", [])[:10]]
                    v = res.get("validation", {})
                    labels = {f"C{n}": c.get("text", "") for n, c in enumerate(res.get("context", []), start=1)}
                    diag = {"raw_answer": runner.LABEL_RE.sub("", g.get("answer") or "").strip(), "status": v.get("status"),
                            "declared": v.get("declared_insufficient"), "evidence": runner._evidence(res),
                            "answer_with_labels": g.get("answer") or "", "context_text": labels}  # 숫자·모델명 검사용 (로컬에만)
                except Exception as exc:  # noqa: BLE001
                    status, error = "error", f"{type(exc).__name__}: {exc}"[:300]
                    resp = {"answer": runner.ABSTAIN_ANSWER, "evidence": [], "abstained": True, "retrieved_chunk_ids": [], "usage": {"total_tokens": 0}}
                    retrieved = []
                ms = round((time.perf_counter() - t1) * 1000)
                out.write(json.dumps({"id": q["id"], "status": status, "error": error, "ms": ms, "response": resp,
                                      "retrieved": retrieved, "diag": diag}, ensure_ascii=False) + "\n")
                out.flush()
                print(f"[{name}] {i}/{len(questions)} {q['id']} {status} {ms}ms", flush=True)


if __name__ == "__main__":
    main()
