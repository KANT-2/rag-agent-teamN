"""RAG-Fusion 시험 (11/24). 기준 = 현재 최고 설정(팀 main 코드, 시험 C 청킹, 프롬프트 v1). 검색만 바꾼다.

질문마다 gpt-6-luna 로 '검색용으로 다르게 쓴 질문' 3개를 만들고(모델명·숫자·오류 코드는 그대로),
원래 질문 + 3개 각각으로 벡터 30 + BM25 30 검색 → 8개 목록을 RRF(k=60)로 합쳐 상위 10.
바꿔 쓰기에 쓴 토큰은 usage 에 그대로 더한다 (실제 API 반환값). 문항당 시간도 잰다 (Runner 제한 60초).
"""
import json
import math
import re
import sys
import time

import gen_lab  # noqa: F401
from gen_chunk import chunking
from gen_lab import CMP, EMB, GEN, KEY, WORK, config

import httpx
from pydantic import BaseModel, Field

from app.config import Step, get_settings
from app.core.fusion.rrf import rrf_fuse
from app.core.generation.providers import get_provider
from app.core.retrieval.tokenizer import tokenize
from app.observability.provider_usage import ProviderUsage
from app.operators import operator
from app.pipeline.offline import build_index
from app.pipeline.online import run_query
from app.submission import runner

VAR_FILE = CMP / "fusion_variants.json"
VARIANTS = json.loads(VAR_FILE.read_text(encoding="utf-8")) if VAR_FILE.exists() else {}
EXTRA = {}  # 질문 → (입력 토큰, 출력 토큰) 바꿔 쓰기 비용
REWRITE = ("다음은 Brother 프린터 설명서 검색에 쓸 사용자 질문입니다. 같은 뜻을 설명서에 나올 법한 다른 표현(동의어, 메뉴·기능 이름, "
           "증상 표현)으로 바꾼 검색용 질문 3개를 만드세요. 모델명·숫자·오류 코드는 그대로 두세요. 한 줄에 하나씩, 번호나 설명 없이 질문만 쓰세요.")


def variants(question: str) -> list[str]:
    hit = VARIANTS.get(question)
    if isinstance(hit, dict):  # 저장해 둔 바꿔 쓰기를 재사용해도 그때 쓴 토큰은 usage 에 그대로 넣는다
        EXTRA[question] = tuple(hit["tokens"])
        return hit["variants"]
    base_url, api_key = get_settings().openai_endpoint(KEY)
    r = get_provider("openai", api_key=api_key, base_url=base_url).generate(
        [{"role": "system", "content": REWRITE}, {"role": "user", "content": question}], GEN, None, 1200)
    EXTRA[question] = (r.input_tokens, r.output_tokens)
    lines = [re.sub(r"^[\-\d.)\s]+", "", x).strip() for x in (r.text or "").splitlines()]
    out = [x for x in lines if len(x) > 4][:3]
    VARIANTS[question] = {"variants": out, "tokens": [r.input_tokens, r.output_tokens]}
    VAR_FILE.write_text(json.dumps(VARIANTS, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def embed(texts: list[str]) -> list[list[float]]:
    base_url, api_key = get_settings().openai_endpoint(KEY)
    r = httpx.post(base_url.rstrip("/") + "/embeddings", headers={"Authorization": f"Bearer {api_key}"},
                   json={"model": EMB, "input": texts}, timeout=60)
    r.raise_for_status()
    vecs = [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
    import numpy as np  # 벡터 검색은 numpy 배열을 받는다 (list 로 넘기면 'shape' 오류)
    return [np.asarray([x / (math.sqrt(sum(y * y for y in v)) or 1) for x in v], dtype=np.float32) for v in vecs]


class MQParams(BaseModel):
    index: str = Field("chunk")
    top_k: int | None = Field(30)
    weight: float = Field(1.0)


@operator("retrieve", "mq_hybrid", "RAG-Fusion (시험용)", MQParams, "질문 4개 × (벡터+BM25) → RRF",
          trace_name="mq_hybrid", needs_embedding=True)
def mq_hybrid(q, p: MQParams, ctx):
    k = p.top_k or 30
    texts = [q.normalized, *variants(q.raw_question)]
    vecs = [ctx.query_vector(p.index)] + (embed(texts[1:]) if len(texts) > 1 else [])
    bm = ctx.idx.bm25(p.index, "kiwi", 1.5, 0.75, "lucene")
    ids = ctx.idx.index_unit_ids(p.index)
    allowed = ctx.allowed_positions(p.index)
    lists, objs = {}, {}
    for i, (t, v) in enumerate(zip(texts, vecs)):
        hits, _ = ctx.vector_search(p.index, v, k, False)
        lists[f"dense{i}"] = [h["chunk_id"] for h in hits if h["chunk_id"] in ctx.idx.by_id]
        for h in hits:
            if h["chunk_id"] in ctx.idx.by_id:
                objs.setdefault(h["chunk_id"], h["score"])
        bh = bm.search(tokenize(t, "kiwi"), k, allowed)
        lists[f"bm25_{i}"] = [ids[h["idx"]] for h in bh]
        for h in bh:
            objs.setdefault(ids[h["idx"]], h["score"])
    fused = rrf_fuse(lists, k=60, weights={}, top_k=ctx.top_k)
    ctx.note["variants"] = texts
    return [ctx.result(f["chunk_id"], f["rrf_score"], f["final_rank"], "mq_rrf", {"ranks": f["ranks"]}, index=p.index)
            for f in fused]


def main() -> None:
    questions = [json.loads(x) for x in (CMP / "submission" / "eval" / "practice_v3.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf"))
    cfg = config("pymupdf", False, False)
    cfg.chunking = chunking(0, False)
    d = cfg.model_dump(mode="json")
    d["retrieval"] = [{"name": "search", "retrievers": [{"op": "mq_hybrid", "params": {"index": "chunk", "top_k": 30}}],
                       "fuse": None, "top_k": 10}]
    cfg = type(cfg).model_validate(d)
    built = build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
    print(f"[색인] fusion: {built.index_version}", flush=True)
    with (CMP / "gen_lab-fusion.jsonl").open("w", encoding="utf-8") as out:
        for i, q in enumerate(questions, start=1):
            t1 = time.perf_counter()
            status, error, diag = "ok", None, {}
            try:
                res = run_query(q["question"], cfg, built.index_version, "compare", openai_api_key=KEY, include_context=True)
                if res.get("error"):
                    raise RuntimeError(str(res["error"])[:300])
                g = res["generation"]
                xi, xo = EXTRA.get(q["question"], (0, 0))
                usage = ProviderUsage(generation_calls=1, input_tokens=g.get("input_tokens", 0) + xi, output_tokens=g.get("output_tokens", 0) + xo)
                resp = runner._response(res, usage, GEN, EMB)
                retrieved = [{"doc": r["document_id"], "pages": r.get("pdf_pages") or [r["pdf_page"]]} for r in res.get("retrieval", [])[:10]]
                v = res.get("validation", {})
                diag = {"raw_answer": runner.LABEL_RE.sub("", g.get("answer") or "").strip(), "status": v.get("status"),
                        "declared": v.get("declared_insufficient"), "evidence": runner._evidence(res),
                        "variants": (VARIANTS.get(q["question"]) or {}).get("variants") if isinstance(VARIANTS.get(q["question"]), dict) else None}
            except Exception as exc:  # noqa: BLE001
                status, error = "error", f"{type(exc).__name__}: {exc}"[:300]
                resp = {"answer": runner.ABSTAIN_ANSWER, "evidence": [], "abstained": True, "retrieved_chunk_ids": [], "usage": {"total_tokens": 0}}
                retrieved = []
            ms = round((time.perf_counter() - t1) * 1000)
            out.write(json.dumps({"id": q["id"], "status": status, "error": error, "ms": ms, "response": resp,
                                  "retrieved": retrieved, "diag": diag}, ensure_ascii=False) + "\n")
            out.flush()
            print(f"[fusion] {i}/{len(questions)} {q['id']} {status} {ms}ms", flush=True)


if __name__ == "__main__":
    main()
