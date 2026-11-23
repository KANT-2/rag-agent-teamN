"""평가 지표 (직접 구현).

정답 판정 단위: **페이지** — (source_file, pdf_page).
청크 크기를 바꾸면 chunk_id 가 바뀌므로, 정답은 청크 ID 가 아니라 원본 PDF 페이지로 관리한다.
검색된 청크의 pdf_pages 중 하나라도 정답 페이지면 그 청크는 '관련 있음'.

- Hit@K        = 1 if 상위 K 개 중 관련 청크가 하나라도 있음 else 0
- MRR@K        = 평균( 1 / 첫 관련 청크 순위 )   (K 안에 없으면 0)
                 예) 첫 정답이 3위 → 1/3 = 0.333
- Recall@K     = (상위 K 개 청크가 덮는 정답 페이지 수) / (정답 페이지 수)
- nDCG@K       = DCG@K / IDCG@K,  DCG = Σ rel_i / log2(i + 1)  (rel ∈ {0,1}, 같은 페이지 중복 득점 없음)
- Latency P50/P95: 정렬 후 선형 보간 백분위수 (numpy.percentile 기본 방식)
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from app.schemas.models import UNSUPPORTED_STATUSES

HIT_KS = (1, 3, 5, 10)     # Hit@K, Recall@K 를 계산하는 K
MRR_KS = (5, 10)           # MRR@K
NDCG_K = 5                 # nDCG@K
Gold = set[tuple[str, int]]  # 정답 페이지 {(source_file, pdf_page)}


def is_relevant(item: dict[str, Any], gold: set[tuple[str, int]]) -> bool:
    return any((item["source_file"], p) in gold for p in item["pdf_pages"])


def first_relevant_rank(retrieved: list[dict[str, Any]], gold: set[tuple[str, int]]) -> int | None:
    for i, r in enumerate(retrieved, start=1):
        if is_relevant(r, gold):
            return i
    return None


def hit_at_k(rank: int | None, k: int) -> bool:
    return rank is not None and rank <= k


def reciprocal_rank(rank: int | None, k: int) -> float:
    return 1.0 / rank if rank is not None and rank <= k else 0.0


def recall_at_k(retrieved: list[dict[str, Any]], gold: set[tuple[str, int]], k: int) -> float:
    if not gold:
        return 0.0
    covered = {(r["source_file"], p) for r in retrieved[:k] for p in r["pdf_pages"]} & gold
    return len(covered) / len(gold)


def ndcg_at_k(retrieved: list[dict[str, Any]], gold: set[tuple[str, int]], k: int) -> float:
    seen: set[tuple[str, int]] = set()
    dcg = 0.0
    for i, r in enumerate(retrieved[:k], start=1):
        new = {(r["source_file"], p) for p in r["pdf_pages"]} & gold - seen
        if new:
            dcg += 1.0 / math.log2(i + 1)
            seen |= new
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(gold), k) + 1))
    return dcg / ideal if ideal else 0.0


def score_retrieval(retrieved: list[dict[str, Any]], gold: Gold) -> dict[str, Any]:
    """질문 하나의 검색 지표 (실험 결과의 문항별 값). 키 이름은 aggregate() 가 읽는 것과 같다."""
    rank = first_relevant_rank(retrieved, gold) if gold else None
    return {"first_gold_rank": rank,
            "hit_at": {str(k): hit_at_k(rank, k) for k in HIT_KS},
            "rr_at": {str(k): reciprocal_rank(rank, k) for k in MRR_KS},
            "recall_at": {str(k): recall_at_k(retrieved, gold, k) for k in HIT_KS},
            f"ndcg@{NDCG_K}": ndcg_at_k(retrieved, gold, NDCG_K)}


def percentile(values: list[float], q: float) -> float | None:
    return float(np.percentile(values, q)) if values else None


def _mean(values: list[float]) -> float | None:
    return round(float(np.mean(values)), 4) if values else None


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    """질문별 결과(score_retrieval 값 포함) 목록 → 실험 요약 지표. 정답 페이지가 있는 문항만 검색 지표에 포함."""
    scored = [r for r in results if r.get("has_gold") and not r.get("error")]
    lat = [r["latency_ms"] for r in results if not r.get("error")]
    out: dict[str, Any] = {"n_questions": len(results), "n_retrieval_scored": len(scored),
                           "n_errors": sum(1 for r in results if r.get("error"))}
    for k in HIT_KS:
        out[f"hit@{k}"] = _mean([r["hit_at"][str(k)] for r in scored])
        out[f"recall@{k}"] = _mean([r["recall_at"][str(k)] for r in scored])
    for k in MRR_KS:
        out[f"mrr@{k}"] = _mean([r["rr_at"][str(k)] for r in scored])
    out[f"ndcg@{NDCG_K}"] = _mean([r[f"ndcg@{NDCG_K}"] for r in scored])
    out["latency_avg_ms"] = round(float(np.mean(lat)), 1) if lat else None
    out["latency_p50_ms"] = round(percentile(lat, 50), 1) if lat else None
    out["latency_p95_ms"] = round(percentile(lat, 95), 1) if lat else None
    gen = [r for r in results if r.get("answer") is not None]
    if gen:
        out["input_tokens_avg"] = round(float(np.mean([r["input_tokens"] for r in gen])), 1)
        out["output_tokens_avg"] = round(float(np.mean([r["output_tokens"] for r in gen])), 1)
        costs = [r["cost_usd"] for r in gen if r.get("cost_usd") is not None]
        out["cost_avg_usd"] = round(float(np.mean(costs)), 6) if costs else None
        # 인용 검증 (규칙 기반) — 답변 '정확도' 가 아님
        out["citation_valid_rate"] = round(sum(r["validation_status"] == "valid" for r in gen) / len(gen), 4)
        unanswerable = [r for r in gen if r.get("answerable") is False]
        answerable = [r for r in gen if r.get("answerable") is not False]
        # Unsupported Answer Rate: 인용 없이·없는 인용으로·틀린 쪽 번호로 답한 비율 (근거 부족 선언은 제외)
        out["unsupported_answer_rate"] = round(sum(r["validation_status"] in UNSUPPORTED_STATUSES
                                                   for r in answerable) / len(answerable), 4) if answerable else None
        out["abstain_rate_unanswerable"] = round(sum(r["validation_status"] == "insufficient_evidence"
                                                     for r in unanswerable) / len(unanswerable), 4) if unanswerable else None
        judged = [r for r in gen if r.get("answer_correct") is not None]
        out["answer_accuracy"] = round(sum(bool(r["answer_correct"]) for r in judged) / len(judged), 4) if judged else None
        out["n_answers_judged"] = len(judged)
    return out
