"""요구사항별·모델별 문맥 자리 배분 (11/25, 로컬 전용). LLM 호출 없음 (하위 질의 임베딩만, 공식 usage 에는 안 들어감).
기준 = A + 용어 사전 (gen_gloss 'gl'). 최종 문맥 예산은 그대로 4개·2,500토큰.
req_slots:
 1) 전체 질문(사전 적용)으로 하이브리드 검색 → 후보 L (50위까지)
 2) 요구사항: 질문을 '?', '가능하다면', '그렇다면', '~며,', '~고,', '그리고' 로 나눠 2개 이상이면 절마다(사전 적용 + 질문 모델) 하이브리드 검색
    모델: 질문 모델이 2개 이상이면 모델마다 그 모델 필터로 전체 질문 검색
 3) 자리 배분: 1번 자리 = L 1위. 요구사항·모델마다 자기 목록 상위 3개 중 L 상위 30 안에도 있는 첫 후보 하나에 자리를 준다
    (관련 없는 후보 강제 금지). 나머지는 L 순서로 채운다.
slots-a   : 생성 캐시 그대로
slots-rep : 생성 캐시 끔 (새로 생성)
"""
import json
import re
import sys

import gen_fusion
import gen_gloss
import gen_hyp2
import gen_mix
import gen_mix4
from gen_mix import CMP, KEY, WORK

from pydantic import BaseModel, Field

from app.core.fusion.rrf import rrf_fuse
from app.core.retrieval.tokenizer import tokenize
from app.operators import operator

SPLIT = re.compile(r"\?|가능하다면|그렇다면|(?<=며),|(?<=고),|그리고")
STATS = {"req": 0, "model": 0, "moved": 0, "q": 0}


def expand(text: str) -> str:
    for pat, add in gen_gloss.GLOSSARY:  # gen_gloss 와 같은 방식: 낱말 뒤에 붙이기
        text = re.sub(f"((?:{pat})\\S*)", r"\g<1> " + add, text)
    return text


def _hybrid(ctx, index, text, qv, k=30):
    hits, _ = ctx.vector_search(index, qv, k, False)
    dense = [h["chunk_id"] for h in hits if h["chunk_id"] in ctx.idx.by_id]
    bm = ctx.idx.bm25(index, "kiwi", 1.5, 0.75, "lucene")
    ids = ctx.idx.indexes[index].chunk_ids
    bm25 = [ids[h["idx"]] for h in bm.search(tokenize(text, "kiwi"), k, ctx.allowed_positions(index))]
    return [f["chunk_id"] for f in rrf_fuse({"dense": dense, "bm25": bm25}, k=60, weights={}, top_k=50)]


class SlotParams(BaseModel):
    index: str = Field("chunk")
    top_k: int | None = Field(30)
    weight: float = Field(1.0)


@operator("retrieve", "req_slots", "요구사항·모델별 자리 배분 (시험용)", SlotParams, "하위 질의별 상위 후보에 문맥 자리를 나눠 준다",
          trace_name="req_slots", needs_embedding=True)
def req_slots(q, p: SlotParams, ctx):
    STATS["q"] += 1
    L = _hybrid(ctx, p.index, q.normalized, ctx.query_vector(p.index))
    models = list(ctx.model_filter or [])
    subs = []
    clauses = [c.strip() for c in SPLIT.split(q.raw_question) if len(c.strip()) >= 8]
    if len(clauses) >= 2:
        STATS["req"] += 1
        texts = [expand(c) + (" " + " ".join(models) if models else "") for c in clauses]
        for t, v in zip(texts, gen_fusion.embed(texts)):
            subs.append(_hybrid(ctx, p.index, t, v))
    if len(models) >= 2:
        STATS["model"] += 1
        saved = ctx.model_filter
        try:
            for m in models:
                ctx.model_filter = [m]
                subs.append(_hybrid(ctx, p.index, q.normalized, ctx.query_vector(p.index)))
        finally:
            ctx.model_filter = saved
    chosen = L[:1]
    gate = set(L[:30])
    for lst in subs:
        pick = next((c for c in lst[:3] if c in gate and c not in chosen), None)
        if pick:
            chosen.append(pick)
    if any(c not in L[:len(chosen)] for c in chosen):
        STATS["moved"] += 1
    order = chosen + [c for c in L if c not in chosen]
    ctx.note["slots"] = {"clauses": len(clauses), "models": models, "chosen": chosen}
    return [ctx.result(c, 1.0 / (i + 1), i + 1, "req_slots", {}, index=p.index) for i, c in enumerate(order[: ctx.top_k])]


def variant(name: str, content: str):
    cfg = gen_gloss.variant("gl", content)
    d = cfg.model_dump(mode="json")
    stage = d["retrieval"][0]
    stage["retrievers"] = [{"op": "req_slots", "params": {"index": "chunk", "top_k": 30}}]
    stage["fuse"] = None
    if name.endswith("rep"):
        d["cache"]["llm_generation"] = "bypass"
    return type(cfg).model_validate(d)


def main() -> None:
    names = sys.argv[1:] or ["slots-a", "slots-rep"]
    content = gen_mix4.content_with_guides()
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    questions = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for name in names:
        STATS.update(req=0, model=0, moved=0, q=0)
        cfg = variant(name, content)
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version}", flush=True)
        gen_gloss.run(name, cfg, built.index_version, questions, CMP / "private_day1" / f"gen_lab-{name}-day1.jsonl")
        print(f"[{name}] 요구사항으로 나눈 질문 {STATS['req']} · 모델로 나눈 질문 {STATS['model']} · 문맥 순서가 바뀐 질문 {STATS['moved']} / {STATS['q']}", flush=True)


if __name__ == "__main__":
    main()
