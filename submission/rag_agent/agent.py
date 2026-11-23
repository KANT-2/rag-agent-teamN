"""질문 하나에 답한다: 모델 코드 찾기 → 검색(A/B/C) → 답변 생성 → 근거 정리.

반환 형식(answer, evidence, abstained, retrieved_chunk_ids, usage, meta)은
response.finalize_response 가 Runner 형식으로 다듬는다. meta 는 로그에만 남는다.
"""

import time

from . import cache
from .config import (
    ABSTAIN_ANSWER,
    CACHE_MODE,
    CONTEXT_K,
    CROSS_MODEL_K,
    EMBEDDING_MODEL,
    GENERATION_MODEL,
    RERANK_CANDIDATES,
    RETRIEVAL_MODE,
)
from .generator import generate, rerank
from .llm import embed_query
from .product_codes import detect_models
from .retrieval import chunk, retrieve, retrieve_cross

OUT_OF_SCOPE_ANSWER = "질문한 모델은 이 설명서의 지원 대상(10개 모델)이 아니어서 확인할 수 없습니다."


def _usage(gen_calls: list[dict], cache_hit: bool = False) -> dict:
    """규격 v2 usage. 생성 LLM 호출 토큰을 모두 더한다 (12절). 임베딩 토큰은 넣지 않는다 (14절, 로그 meta 에만).
    cache_hit=True 는 캐시로 답해서 LLM·임베딩 API 를 전혀 부르지 않았을 때만 (13절, 이때 토큰 0)."""
    inp = sum(u["input_tokens"] for u in gen_calls)
    out = sum(u["output_tokens"] for u in gen_calls)
    return {
        "model": GENERATION_MODEL,
        "input_tokens": inp,
        "output_tokens": out,
        "total_tokens": inp + out,
        "embedding_model": EMBEDDING_MODEL,
        "cache_hit": cache_hit,
    }


def _evidence(c: dict) -> dict:
    return {
        "document_id": c["document_id"],
        "pdf_page": c["pdf_page"],
        "title": c["title"],
        "section": c["section"] + (f" > {c['subheading']}" if c.get("subheading") and c["subheading"] != c["title"] else ""),
        "url": c.get("extra", {}).get("source_url"),
    }


def answer_question(question: str, mode: str | None = None) -> dict:
    """캐시(EXP-004)를 거쳐 답한다. 적중이면 LLM·임베딩을 부르지 않는다 (토큰 0)."""
    if CACHE_MODE and question.strip():
        t0 = time.perf_counter()
        hit = cache.get(question)
        if hit is not None:
            ms = round((time.perf_counter() - t0) * 1000)
            return {**hit, "usage": _usage([], cache_hit=True), "meta": {"cache": "hit", "timings_ms": {"total": ms}}}
        result = _answer(question, mode)
        result["meta"]["cache"] = "miss"
        if result["meta"].get("stage") is None:  # 정상적으로 생성된 답만 저장
            cache.put(question, result)
        return result
    return _answer(question, mode)


def _answer(question: str, mode: str | None = None) -> dict:
    mode = mode or RETRIEVAL_MODE
    t0 = time.perf_counter()
    found = detect_models(question)
    meta: dict = {"mode": mode, "target_models": found.targets, "other_models": found.others, "timings_ms": {}}

    if not question.strip():
        return {"answer": ABSTAIN_ANSWER, "evidence": [], "abstained": True, "usage": _usage([]), "meta": meta}
    if not found.targets and found.others:
        meta["stage"] = "out_of_scope_model"
        return {"answer": OUT_OF_SCOPE_ANSWER, "evidence": [], "abstained": True, "usage": _usage([]), "meta": meta}

    # 1) 검색
    qvec, emb_usage = embed_query(question)
    result = retrieve(question, qvec, found.targets, mode="vector" if mode == "vector" else "hybrid")
    meta["timings_ms"]["embed"] = emb_usage["ms"]
    meta["embedding_input_tokens"] = emb_usage["input_tokens"]  # 응답 usage 에는 안 넣음 (규격 14절)
    meta["retrieval"] = result.trace
    hits = [h.idx for h in result.hits]
    gen_calls: list[dict] = []

    # 2) 재정렬 (C)
    if mode == "rerank" and hits:
        candidates = hits[:RERANK_CANDIDATES]
        order, rr_usage = rerank(question, found.targets, [chunk(i) for i in candidates], top=CONTEXT_K)
        gen_calls.append(rr_usage)
        meta["timings_ms"]["rerank"] = rr_usage["ms"]
        reranked = [candidates[j] for j in order]
        # LLM 이 고르지 않은 후보는 원래 순서대로 뒤에 붙인다 (retrieved_chunk_ids 용)
        hits = reranked + [i for i in hits if i not in reranked]
        meta["rerank"] = {
            "before": [chunk(i)["chunk_id"] for i in candidates],
            "after": [chunk(i)["chunk_id"] for i in reranked],
        }
        context_idx = reranked or hits[:CONTEXT_K]
    else:
        context_idx = hits[:CONTEXT_K]

    retrieved_ids = [chunk(i)["chunk_id"] for i in hits[:20]]
    if not context_idx:
        meta["stage"] = "no_candidates"
        return {
            "answer": ABSTAIN_ANSWER,
            "evidence": [],
            "abstained": True,
            "retrieved_chunk_ids": retrieved_ids,
            "usage": _usage(gen_calls),
            "meta": meta,
        }

    # 2-1) EXP-003: 같은 설명서의 다른 모델 전용 조각을 뒤에 덧붙인다
    if CROSS_MODEL_K > 0 and found.targets:
        extra = [h.idx for h in retrieve_cross(question, qvec, found.targets, CROSS_MODEL_K)]
        context_idx = list(context_idx) + [i for i in extra if i not in context_idx]
        meta["cross_model_chunk_ids"] = [chunk(i)["chunk_id"] for i in extra]

    # 3) 답변 생성
    context = [chunk(i) for i in context_idx]
    out, g_usage, g_meta = generate(question, found.targets, context)
    gen_calls.append(g_usage)
    meta.update(g_meta)
    meta["timings_ms"]["generate"] = g_usage["ms"]
    meta["llm_calls"] = gen_calls
    meta["context_chunk_ids"] = [c["chunk_id"] for c in context]

    abstained = bool(out.get("abstained"))
    picked = [n for n in out.get("evidence", []) if isinstance(n, int) and 1 <= n <= len(context)]
    if abstained:
        evidence = []
    else:
        chosen = picked or [1, 2][: len(context)]  # 근거 번호를 안 줬으면 상위 조각으로 대신
        evidence = [_evidence(context[n - 1]) for n in chosen]
    meta["picked"] = picked
    meta["timings_ms"]["total"] = round((time.perf_counter() - t0) * 1000)

    return {
        "answer": (out.get("answer") or "").strip() or ABSTAIN_ANSWER,
        "evidence": evidence,
        "abstained": abstained,
        "retrieved_chunk_ids": retrieved_ids,
        "usage": _usage(gen_calls),
        "meta": meta,
    }
