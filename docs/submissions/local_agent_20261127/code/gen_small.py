"""H7 작은 조각 (11/25, 로컬 전용). 주제 경계(쪽 → 섹션 → 구조 단위: 표 행·절차)는 그대로 두고,
구조 단위를 묶는 상한만 900자 → S자로 줄인다 (chunking structured size). lab 화면 설정만으로 옮길 수 있음.
--probe : 상한 400·250자 색인을 만들고 (임베딩 호출), 문맥 N개일 때 필수 근거·정답 쪽·예상 토큰을 잰다 (생성 없음).
이름을 주면 생성: s400c12-1 → 상한 400자, 문맥 12개, 1회차. 연습 세트는 이름 끝에 -prac (예: s400c12-1-prac).
토큰 예상: build_prompt 글자 수 × 0.545 (문맥 4개·16개 실측으로 맞춘 값).
"""
import json
import math
import statistics
import sys

import gen_gloss
import gen_h5json
import gen_mix
import gen_mix4
import rank_probe
import retr_sweep
from gen_mix import CMP, KEY, WORK

from app.observability.tracer import Tracer
from app.pipeline.index_store import load_index
from app.pipeline.online import assemble_context, build_prompt, retrieve

sys.stdout.reconfigure(encoding="utf-8")
M, PER_CHAR, TOK4, CHARS4 = 174000, 0.545, 1978, 3283


def cfg_for(size: int, n: int, bypass: bool = False):
    base = gen_gloss.variant("a", gen_h5json.content_h5())
    d = base.model_dump(mode="json")
    for lv in d["chunking"]["levels"]:
        for st in lv["steps"]:
            if st["op"] == "structured":
                st["params"]["size"] = size
    d["retrieval"][0]["top_k"] = max(30, n)
    d["context"]["params"].update(top_k=n, max_tokens=max(2500, n * 700))
    if bypass:
        d["cache"]["llm_generation"] = "bypass"
    return type(base).model_validate(d)


def adj(x):
    return 5 * (1 - x / M) if x < M else -15 * math.log2(x / M)


def probe(pdfs) -> None:
    split = json.loads((CMP / "submission" / "eval" / "practice_v3_SPLIT.json").read_text(encoding="utf-8"))
    hold = set(split["보류(holdout)"])
    sets = {"day1": retr_sweep.load(CMP / "private_day1" / "day1_dev.jsonl"),
            "prac": [q for q in retr_sweep.load(CMP / "submission" / "eval" / "practice_v3.jsonl") if q["id"] not in hold]}
    rows = []
    for size, ns in ((900, (4,)), (400, (6, 8, 10, 12)), (250, (8, 12, 16, 20))):
        cfg0 = cfg_for(size, max(ns))
        built = gen_mix.build_index(cfg0, "compare", pdfs=pdfs, openai_api_key=KEY)
        idx = load_index(built.index_version)
        print(f"[색인] 상한 {size}자: {built.index_version} 조각 {built.chunk_count}개", flush=True)
        cache = {}
        for sname, qs in sets.items():
            for q in qs:
                res, _, ctx, _ = retrieve(q["question"], cfg0, idx, Tracer("online"), openai_api_key=KEY)
                cache[(sname, q["id"])] = (q, res, ctx)
        for n in ns:
            cfg = cfg_for(size, n)
            need = need_tot = 0
            got = []
            tally = {"day1": [0, 0], "prac": [0, 0]}
            chars = []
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
            per_q = TOK4 + PER_CHAR * (statistics.mean(chars) - CHARS4)
            row = {"size": size, "ctx": n, "chunks": built.chunk_count, "need": f"{need}/{need_tot}", "need_items": got,
                   "day1": f"{tally['day1'][0]}/{tally['day1'][1]}", "prac": f"{tally['prac'][0]}/{tally['prac'][1]}",
                   "per_q": round(per_q), "sub": round(per_q * 66), "adj": round(adj(per_q * 66), 2)}
            rows.append(row)
            print(f"상한 {size}자 · 문맥 {n:2}개 | 필수 근거 {row['need']} {got} | 실제형 정답쪽 {row['day1']} | 연습 {row['prac']} | "
                  f"문항당 약 {row['per_q']} → 제출 1건 약 {row['sub'] / 1e4:.1f}만 (보정 {row['adj']:+.2f})", flush=True)
    (CMP / "private_day1" / "small_probe_result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    if "--probe" in sys.argv:
        probe(pdfs)
        return
    split = json.loads((CMP / "submission" / "eval" / "practice_v3_SPLIT.json").read_text(encoding="utf-8"))
    hold = set(split["보류(holdout)"])
    day1 = retr_sweep.load(CMP / "private_day1" / "day1_dev.jsonl")
    prac = [q for q in retr_sweep.load(CMP / "submission" / "eval" / "practice_v3.jsonl") if q["id"] not in hold]
    for name in sys.argv[1:]:
        tag = name.split("-")[0]  # s400c12
        size, n = int(tag[1:tag.index("c")]), int(tag[tag.index("c") + 1:])
        cfg = cfg_for(size, n, bypass=True)
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        is_prac = name.endswith("-prac")
        print(f"[색인] {name}: {built.index_version} 조각 {built.chunk_count}개 | 상한 {size}자 · 문맥 {n}개 | {'연습 41' if is_prac else '실제형 31'}", flush=True)
        out = CMP / f"gen_lab-{name}.jsonl" if is_prac else CMP / "private_day1" / f"gen_lab-{name}-day1.jsonl"
        gen_gloss.run(name, cfg, built.index_version, prac if is_prac else day1, out)


if __name__ == "__main__":
    main()
