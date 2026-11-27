"""가설 2: Cross-encoder 재정렬 점검 (11/25, 로컬 전용, LLM 생성 호출 없음 — 질문 임베딩은 캐시, 재정렬은 이 PC CPU).
검색 후보 30개 → lab post 'rerank'(모델 2종) → 문맥 N개. lab 화면 설정만으로 옮길 수 있음 (post: rerank).
조각: 900자(지금) · 400자(H7). 측정: 필수 근거, 정답 쪽, 예상 토큰, 질문당 재정렬 시간.
질문 원문은 출력하지 않는다.
실행: python -u rerank_probe.py
"""
import json
import statistics
import sys
import time

import gen_mix
import gen_mix4
import gen_small
import rank_probe
import retr_sweep
from gen_mix import CMP, KEY, WORK

from app.observability.tracer import Tracer
from app.pipeline.index_store import load_index
from app.pipeline.online import assemble_context, build_prompt, retrieve

sys.stdout.reconfigure(encoding="utf-8")
MODELS = {"mMiniLM": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", "bge-m3": "BAAI/bge-reranker-v2-m3"}
# (조각 상한, 모델명 색인, 재정렬 모델 이름 목록, 문맥 개수들) — H7 작은 조각은 실제형에서 떨어져 900자 중심으로
PLAN = [(900, False, [None, "mMiniLM", "bge-m3"], (4, 6)), (900, True, [None, "mMiniLM", "bge-m3"], (4, 6))]
if "--small" in sys.argv:  # 작은 조각(H7) + 모델명 색인 + bge-m3 재정렬: 청킹 보완 재시험
    PLAN = [(400, True, ["bge-m3"], (4, 6, 8))]  # 250자는 H7 생성에서 더 나빴고 시간이 두 배라 뺌


def cfg_for(size: int, n: int, model: str | None, bypass: bool = False, models_idx: bool = False):
    cfg = gen_small.cfg_for(size, n, bypass)
    d = cfg.model_dump(mode="json")
    if models_idx:
        d["indexes"][0]["represent"]["params"]["models"] = True
    if model:
        d["post"] = list(d.get("post") or []) + [{"op": "rerank", "params": {"model": model, "top_k": None, "text": "index"}}]
    return type(cfg).model_validate(d)


def main() -> None:
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    split = json.loads((CMP / "submission" / "eval" / "practice_v3_SPLIT.json").read_text(encoding="utf-8"))
    hold = set(split["보류(holdout)"])
    sets = {"day1": retr_sweep.load(CMP / "private_day1" / "day1_dev.jsonl"),
            "prac": [q for q in retr_sweep.load(CMP / "submission" / "eval" / "practice_v3.jsonl") if q["id"] not in hold]}
    rows = []
    for size, midx, mnames, ns in PLAN:
        for mname in mnames:
            model = MODELS.get(mname) if mname else None
            cfg0 = cfg_for(size, max(ns), model, models_idx=midx)
            built = gen_mix.build_index(cfg0, "compare", pdfs=pdfs, openai_api_key=KEY)
            idx = load_index(built.index_version)
            cache, secs = {}, []
            for sname, qs in sets.items():
                for q in qs:
                    t0 = time.perf_counter()
                    res, _, ctx, _ = retrieve(q["question"], cfg0, idx, Tracer("online"), openai_api_key=KEY)
                    secs.append(time.perf_counter() - t0)
                    cache[(sname, q["id"])] = (q, res, ctx)
            label = f"{size}자{' +모델명' if midx else ''} · {mname or '재정렬 없음'}"
            for n in ns:
                cfg = cfg_for(size, n, model, models_idx=midx)
                need = need_tot = 0
                got, chars = [], []
                tally = {"day1": [0, 0], "prac": [0, 0]}
                for (sname, qid), (q, res, ctx) in cache.items():
                    ctx.cfg = cfg
                    recs, _ = assemble_context(ctx, res, None)
                    msgs, _ = build_prompt(ctx, q["question"], recs, ["context_assembly"])
                    chars.append(sum(len(m["content"]) for m in msgs))
                    by = {h.chunk_id: h for h in res}
                    chosen = [by[r.chunk_id] for r in recs if r.chunk_id in by]
                    if sname == "day1":
                        for _, doc, pages, w in rank_probe.NEED.get(qid, []):
                            need_tot += 1
                            ok = bool(rank_probe.ranks(chosen, doc, pages, w))
                            need += ok
                            if ok:
                                got.append(f"{qid}:{w}")
                    gold = retr_sweep.gold_set(q)
                    if q.get("expect_abstain") or q.get("hard_unans") or not gold:
                        continue
                    pg = {(h.document_id, p) for h in chosen for p in (h.pdf_pages or [h.pdf_page])}
                    okg = bool(pg & gold) or (sname == "day1" and any(retr_sweep.page_has_answer(q, dd, p) for dd, p in pg))
                    tally[sname][0] += okg
                    tally[sname][1] += 1
                per_q = gen_small.TOK4 + gen_small.PER_CHAR * (statistics.mean(chars) - gen_small.CHARS4)
                row = {"label": label, "ctx": n, "need": f"{need}/{need_tot}", "need_items": got,
                       "day1": f"{tally['day1'][0]}/{tally['day1'][1]}", "prac": f"{tally['prac'][0]}/{tally['prac'][1]}",
                       "per_q": round(per_q), "sub": round(per_q * 66), "sec_per_q": round(statistics.median(secs), 2)}
                rows.append(row)
                print(f"{label:22} 문맥 {n}개 | 필수 근거 {row['need']} {got} | 실제형 정답쪽 {row['day1']} | 연습 {row['prac']} | "
                      f"문항당 약 {row['per_q']} → 제출 1건 약 {row['sub'] / 1e4:.1f}만 | 검색 시간(중앙) {row['sec_per_q']}초", flush=True)
    (CMP / "private_day1" / "rerank_probe_result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
