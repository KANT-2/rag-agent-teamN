"""검색 설정 훑어보기 (11/25, 로컬 전용, LLM 생성 호출 없음 — 질문 임베딩은 캐시).
기준 = H5 JSON판 내용 + 설정 A. 검색 단계(융합·가중치·BM25 토크나이저·후보 수)만 바꿔 문맥 4칸을 비교한다.
모두 랩 화면 설정만으로 옮길 수 있는 항목이다 (코드 추가 없음).
측정: 필수 근거 회수(rank_probe.NEED, 9개), 정답 쪽이 문맥 4칸/검색 10위 안에 있는 문항 비율, 기준 대비 문맥이 바뀐 문항.
세트: 실제형 31(private_day1) + 연습 61 중 보류 20 을 뺀 개발 문항. 질문 원문은 출력하지 않는다.
실행: python retr_sweep.py [--show]
"""
import copy
import json
import re
import sys

import pymupdf

import gen_gloss
import gen_h5json
import gen_mix
import gen_mix4
import rank_probe
from gen_mix import CMP, KEY, WORK

from app.observability.tracer import Tracer
from app.pipeline.index_store import load_index
from app.pipeline.online import assemble_context, retrieve

sys.stdout.reconfigure(encoding="utf-8")


def load(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def variants(base: dict) -> dict[str, dict]:
    r0 = base["retrieval"][0]

    def v(fn):
        d = copy.deepcopy(base)
        fn(d["retrieval"][0])
        return d

    def ret(stage, op):
        return next(r for r in stage["retrievers"] if r["op"] == op)

    out = {"기준(RRF k60, 1:1)": base}
    for k in (20, 120):
        out[f"RRF k{k}"] = v(lambda s, k=k: s["fuse"]["params"].update(k=k))
    for w in (0.5, 0.7, 1.5, 2.0):
        out[f"BM25 가중치 {w}"] = v(lambda s, w=w: ret(s, "bm25")["params"].update(weight=w))
    for norm in ("minmax", "zscore"):
        out[f"점수 가중합 {norm}"] = v(lambda s, n=norm: s.update(fuse={"op": "weighted", "params": {"normalize": n}}))
    for tok in ("char_bigram", "whitespace"):
        out[f"BM25 {tok}"] = v(lambda s, t=tok: ret(s, "bm25")["params"].update(tokenizer=t))
    out["BM25 char_bigram + 가중치 0.7"] = v(lambda s: ret(s, "bm25")["params"].update(tokenizer="char_bigram", weight=0.7))
    out["후보 50+50"] = v(lambda s: [r["params"].update(top_k=50) for r in s["retrievers"]])
    _ = r0
    return out


_PAGES: dict = {}
_NUM = re.compile(r"\d+(?:[.,]\d+)*")
DETAIL = {"BM25 whitespace", "BM25 가중치 0.7", "점수 가중합 zscore", "RRF k20"}
per: dict = {}


def page_has_answer(q, doc, page) -> bool:
    """judge_all._page_has_answer 와 같은 규칙 (실제형 세트만): 그 쪽에 정답의 핵심 숫자가 모두 있으면 맞는 근거."""
    nums = [n.replace(",", "") for n in _NUM.findall(q.get("gold_answer", "")) if len(n.replace(",", "")) >= 2]
    if not nums or not doc:
        return False
    if doc not in _PAGES:
        pdf = CMP / "submission" / "data" / "raw" / f"{doc}.pdf"
        if not pdf.exists():
            _PAGES[doc] = []
        else:
            with pymupdf.open(pdf) as d:
                _PAGES[doc] = [x.get_text("text").replace(",", "") for x in d]
    pages = _PAGES[doc]
    return 1 <= page <= len(pages) and all(n in pages[page - 1] for n in nums)


def gold_set(q):
    return {(d, p) for d, p in q.get("gold_pages", [])}


def main() -> None:
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    base_cfg = gen_gloss.variant("a", gen_h5json.content_h5())
    base = base_cfg.model_dump(mode="json")
    if "--show" in sys.argv:
        print(json.dumps({"retrieval": base["retrieval"], "context": base["context"], "post": base.get("post")}, ensure_ascii=False, indent=1))
        return
    built = gen_mix.build_index(base_cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
    idx = load_index(built.index_version)
    split = json.loads((CMP / "submission" / "eval" / "practice_v3_SPLIT.json").read_text(encoding="utf-8"))
    hold = set(split["보류(holdout)"])
    day1 = load(CMP / "private_day1" / "day1_dev.jsonl")
    prac = [q for q in load(CMP / "submission" / "eval" / "practice_v3.jsonl") if q["id"] not in hold]
    print(f"[색인] {built.index_version} 조각 {built.chunk_count}개 | 실제형 {len(day1)} · 연습(보류 제외) {len(prac)}", flush=True)
    base_ctx: dict[str, list] = {}
    rows = []
    for name, d in variants(base).items():
        cfg = type(base_cfg).model_validate(d)
        stat = {"need": 0, "need_tot": 0}
        changed = {"day1": [], "prac": []}
        for setname, qs in (("day1", day1), ("prac", prac)):
            g4 = g10 = n = 0
            for q in qs:
                res, _, ctx, _ = retrieve(q["question"], cfg, idx, Tracer("online"), openai_api_key=KEY)
                recs, _ = assemble_context(ctx, res, None)
                ids = [r.chunk_id for r in recs]
                by = {h.chunk_id: h for h in res}
                chosen = [by[c] for c in ids if c in by]
                key = (setname, q["id"])
                if name.startswith("기준"):
                    base_ctx[key] = ids
                elif base_ctx.get(key) != ids:
                    changed[setname].append(q["id"])
                if setname == "day1":
                    for _, doc, pages, word in rank_probe.NEED.get(q["id"], []):
                        stat["need_tot"] += 1
                        stat["need"] += bool(rank_probe.ranks(chosen, doc, pages, word))
                gold = gold_set(q)
                if q.get("expect_abstain") or q.get("hard_unans") or not gold:
                    continue
                n += 1
                pg = lambda hs: {(h.document_id, p) for h in hs for p in (h.pdf_pages or [h.pdf_page])}  # noqa: E731
                ok = lambda hs: bool(pg(hs) & gold) or (setname == "day1" and any(page_has_answer(q, d, p) for d, p in pg(hs)))  # noqa: E731
                g4 += ok(chosen)
                g10 += ok(res[:10])
                if name.startswith("기준") or name in DETAIL:
                    per.setdefault(name, {})[f"{setname}:{q['id']}"] = (ok(chosen), ok(res[:10]))
            stat[setname] = (g4, g10, n)
        rows.append((name, stat, changed))
        s1, s2 = stat["day1"], stat["prac"]
        print(f"{name:28} | 필수 근거 {stat['need']}/{stat['need_tot']} | 실제형 정답쪽@문맥 {s1[0]}/{s1[2]} @10 {s1[1]}/{s1[2]} | "
              f"연습 @문맥 {s2[0]}/{s2[2]} @10 {s2[1]}/{s2[2]} | 문맥 바뀐 문항 실제형 {len(changed['day1'])} 연습 {len(changed['prac'])}", flush=True)
    (CMP / "private_day1" / "retr_sweep_result.json").write_text(
        json.dumps({"rows": [{"name": n, "stat": s, "changed": c} for n, s, c in rows], "per": per}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    b = per.get("기준(RRF k60, 1:1)", {})
    for name in DETAIL:
        o = per.get(name, {})
        gain = [k for k in o if o[k][0] and not b.get(k, (0, 0))[0]]
        loss = [k for k in o if b.get(k, (0, 0))[0] and not o[k][0]]
        print(f"[문맥 정답쪽 변화] {name}: 얻음 {gain} | 잃음 {loss}", flush=True)


if __name__ == "__main__":
    main()
