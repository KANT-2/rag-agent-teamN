"""가설 N1 진단 (11/26, 로컬 전용, 생성 호출 없음). 지금 설정(rb4: 900자+모델명 색인, 벡터30+BM25 30 → RRF 30 → bge 재정렬 → 문맥 4)에서
필요한 근거가 ① 두 검색기 합집합에 있는지 ② RRF 30개 안에 있는지 ③ 마지막 4개에 남는지를 단계별로 본다.
시험 A = 지금(RRF 30개를 재정렬), 시험 B = 합집합 전체(최대 60개)를 재정렬. 문맥 4개·토큰 한도·프롬프트는 같다.
근거 판정: 필수 근거표(rank_probe.NEED, 사람이 원문 대조한 9개) + 정답 쪽 또는 정답 수치가 든 쪽(retr_sweep, 대체 근거 인정).
"""
import json
import statistics
import time

import gen_mix
import gen_mix4
import rank_probe
import rerank_probe
import retr_sweep
from gen_mix import CMP, KEY, WORK

from app.observability.tracer import Tracer
from app.pipeline.index_store import load_index
from app.pipeline.online import assemble_context, retrieve


def variant(top_k: int, rerank: bool):
    cfg = rerank_probe.cfg_for(900, 4, rerank_probe.MODELS["bge-m3"] if rerank else None, models_idx=True)
    d = cfg.model_dump(mode="json")
    d["retrieval"][0]["top_k"] = top_k
    return type(cfg).model_validate(d)


def final4(q, cfg, idx):
    t = time.perf_counter()
    res, _, ctx, _ = retrieve(q["question"], cfg, idx, Tracer("online"), openai_api_key=KEY)
    sec = time.perf_counter() - t
    ctx.cfg = cfg
    recs, _ = assemble_context(ctx, res, None)
    by = {h.chunk_id: h for h in res}
    return [by[r.chunk_id] for r in recs if r.chunk_id in by], res, sec


def gold_ok(q, hits, day1):
    gold = retr_sweep.gold_set(q)
    pg = {(h.document_id, p) for h in hits for p in (h.pdf_pages or [h.pdf_page])}
    return bool(pg & gold) or (day1 and any(retr_sweep.page_has_answer(q, d, p) for d, p in pg))


def main() -> None:
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    split = json.loads((CMP / "submission" / "eval" / "practice_v3_SPLIT.json").read_text(encoding="utf-8"))
    hold = set(split["보류(holdout)"])
    sets = {"day1": retr_sweep.load(CMP / "private_day1" / "day1_dev.jsonl"),
            "prac": [q for q in retr_sweep.load(CMP / "submission" / "eval" / "practice_v3.jsonl") if q["id"] not in hold]}
    cu, ca, cb = variant(60, False), variant(30, True), variant(60, True)
    idx = load_index(gen_mix.build_index(ca, "compare", pdfs=pdfs, openai_api_key=KEY).index_version)
    rows, secs_a, secs_b = [], [], []
    for sname, qs in sets.items():
        for q in qs:
            _, union, _ = final4(q, cu, idx)          # 재정렬 없는 RRF 순서의 합집합 (앞 30개 = 지금 후보)
            fa, _, sa = final4(q, ca, idx)
            fb, _, sb = final4(q, cb, idx)
            secs_a.append(sa); secs_b.append(sb)
            row = {"set": sname, "id": q["id"], "n_union": len(union),
                   "a_pages": [(h.document_id, h.pdf_pages or [h.pdf_page]) for h in fa],
                   "b_pages": [(h.document_id, h.pdf_pages or [h.pdf_page]) for h in fb], "need": []}
            for nm, doc, pages, key in (rank_probe.NEED.get(q["id"], []) if sname == "day1" else []):
                r_u = rank_probe.ranks(union, doc, pages, key)
                row["need"].append({"name": nm, "union_rank": r_u, "in_rrf30": bool(r_u and r_u <= 30),
                                    "in_a4": bool(rank_probe.ranks(fa, doc, pages, key)), "in_b4": bool(rank_probe.ranks(fb, doc, pages, key))})
            if not (q.get("expect_abstain") or q.get("hard_unans") or not retr_sweep.gold_set(q)):
                d1 = sname == "day1"
                row["gold"] = {"union": gold_ok(q, union, d1), "rrf30": gold_ok(q, union[:30], d1), "a4": gold_ok(q, fa, d1), "b4": gold_ok(q, fb, d1)}
            rows.append(row)
            print(f"{sname} {q['id']} 합집합 {len(union)}개 | 4개 같음 {row['a_pages'] == row['b_pages']}", flush=True)
    out = {"rows": rows, "sec_a_median": statistics.median(secs_a), "sec_b_median": statistics.median(secs_b),
           "sec_a_p95": sorted(secs_a)[int(len(secs_a) * 0.95) - 1], "sec_b_p95": sorted(secs_b)[int(len(secs_b) * 0.95) - 1]}
    (CMP / "private_day1" / "n1_probe_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for s in ("day1", "prac"):
        g = [r["gold"] for r in rows if r["set"] == s and "gold" in r]
        print(f"[{s}] 정답(또는 대체) 근거 — 합집합 {sum(x['union'] for x in g)}/{len(g)} · RRF30 {sum(x['rrf30'] for x in g)} · A 최종4 {sum(x['a4'] for x in g)} · B 최종4 {sum(x['b4'] for x in g)} | 최종 4개가 바뀐 문항 {sum(r['a_pages'] != r['b_pages'] for r in rows if r['set'] == s)}")
    nd = [n for r in rows for n in r["need"]]
    print(f"[필수 근거 {len(nd)}개] 합집합 {sum(n['union_rank'] is not None for n in nd)} · RRF30 {sum(n['in_rrf30'] for n in nd)} · A 최종4 {sum(n['in_a4'] for n in nd)} · B 최종4 {sum(n['in_b4'] for n in nd)}")
    for n in nd:
        print(f"   {n['name']}: 합집합 순위 {n['union_rank']} | RRF30 {n['in_rrf30']} | A {n['in_a4']} | B {n['in_b4']}")
    print(f"검색+재정렬 시간 중앙 A {out['sec_a_median']:.2f}초 / B {out['sec_b_median']:.2f}초, P95 A {out['sec_a_p95']:.2f} / B {out['sec_b_p95']:.2f}")


if __name__ == "__main__":
    main()
