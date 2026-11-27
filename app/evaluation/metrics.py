"""Evaluation metrics with explicit units and denominators.

Legacy Hit/Recall/MRR and ndcg@5 retain their published chunk-rank semantics.
The legacy nDCG mixes chunk gains and page IDCG; use page_ndcg@5 for a
consistent distinct-page ranking. Neither metric establishes that the answer
span survived. Final-context evidence anchors measure that separately.

Existing latency/retrieval means are conditional on successful runs. New
*_all_attempts metrics include failures so a timeout cannot improve a result.
Abstention declarations are observed behavior; partial/full abstention and
answer correctness require an explicit review judgement.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from app.evaluation.annotations import answerability
from app.evaluation.evidence import score_evidence
from app.schemas.models import UNSUPPORTED_STATUSES

HIT_KS = (1, 3, 5, 10)
MRR_KS = (5, 10)
NDCG_K = 5
METRICS_VERSION = "evidence-v2"
Gold = set[tuple[str, int]]


def is_relevant(item: dict[str, Any], gold: Gold) -> bool:
    return any((item["source_file"], p) in gold for p in item["pdf_pages"])


def first_relevant_rank(retrieved: list[dict[str, Any]], gold: Gold) -> int | None:
    return next((i for i, r in enumerate(retrieved, start=1) if is_relevant(r, gold)), None)


def hit_at_k(rank: int | None, k: int) -> bool:
    return rank is not None and rank <= k


def reciprocal_rank(rank: int | None, k: int) -> float:
    return 1.0 / rank if rank is not None and rank <= k else 0.0


def recall_at_k(retrieved: list[dict[str, Any]], gold: Gold, k: int) -> float:
    covered = {(r["source_file"], p) for r in retrieved[:k] for p in r["pdf_pages"]} & gold
    return len(covered) / len(gold) if gold else 0.0


def ndcg_at_k(retrieved: list[dict[str, Any]], gold: Gold, k: int) -> float:
    """Historical metric. Retained for existing results; not comparable across chunk sizes."""
    seen: Gold = set()
    dcg = 0.0
    for i, r in enumerate(retrieved[:k], start=1):
        new = ({(r["source_file"], p) for p in r["pdf_pages"]} & gold) - seen
        if new:
            dcg += 1.0 / math.log2(i + 1)
            seen |= new
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(gold), k) + 1))
    return dcg / ideal if ideal else 0.0


def ranked_pages(retrieved: list[dict[str, Any]]) -> list[tuple[str, int]]:
    """Project chunk rank to distinct pages, in each chunk's declared page order."""
    return list(dict.fromkeys((r["source_file"], p) for r in retrieved for p in r["pdf_pages"]))


def page_ndcg_at_k(retrieved: list[dict[str, Any]], gold: Gold, k: int) -> float:
    pages = ranked_pages(retrieved)[:k]
    dcg = sum(1.0 / math.log2(i + 1) for i, page in enumerate(pages, 1) if page in gold)
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(gold), k) + 1))
    return dcg / ideal if ideal else 0.0


def score_retrieval(retrieved: list[dict[str, Any]], gold: Gold) -> dict[str, Any]:
    rank = first_relevant_rank(retrieved, gold) if gold else None
    return {"metrics_version": METRICS_VERSION, "first_gold_rank": rank,
            "hit_at": {str(k): hit_at_k(rank, k) for k in HIT_KS},
            "rr_at": {str(k): reciprocal_rank(rank, k) for k in MRR_KS},
            "recall_at": {str(k): recall_at_k(retrieved, gold, k) for k in HIT_KS},
            f"ndcg@{NDCG_K}": ndcg_at_k(retrieved, gold, NDCG_K),
            f"page_ndcg@{NDCG_K}": page_ndcg_at_k(retrieved, gold, NDCG_K)}


def score_context(context: list[dict], gold: Gold, units: list | None = None, *,
                  evaluated: bool = True) -> dict[str, Any]:
    """Final context, not the pre-budget retrieval list. Missing context is unmeasured."""
    evidence = score_evidence(context if evaluated else [], units or [])
    return {"context_evaluated": evaluated,
            "context_page_hit": bool(first_relevant_rank(context, gold)) if gold and evaluated else None,
            "context_page_recall": recall_at_k(context, gold, len(context)) if gold and evaluated else None,
            **{f"context_{k}": (v if evaluated or k in ("n_evidence_units", "evidence_check_kind") else None)
               for k, v in evidence.items()}}


def percentile(values: list[float], q: float) -> float | None:
    return float(np.percentile(values, q)) if values else None


def _mean(values: list) -> float | None:
    return round(float(np.mean(values)), 4) if values else None


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _declared(r: dict) -> bool:
    return bool(r.get("declared_insufficient") or r.get("validation_status") == "insufficient_evidence")


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    scored = [r for r in results if r.get("has_gold") and not r.get("error")]
    attempted = [r for r in results if r.get("has_gold")]
    lat = [r["latency_ms"] for r in results if not r.get("error") and r.get("latency_ms") is not None]
    lat_all = [r["latency_ms"] for r in results if r.get("latency_ms") is not None]
    errors = sum(bool(r.get("error")) for r in results)
    out: dict[str, Any] = {"metrics_version": METRICS_VERSION, "legacy_metrics": [f"ndcg@{NDCG_K}"],
        "n_questions": len(results), "n_retrieval_scored": len(scored), "n_retrieval_attempts": len(attempted),
        "n_errors": errors, "error_rate": _rate(errors, len(results)),
        "request_success_rate": _rate(len(results) - errors, len(results))}
    for k in HIT_KS:
        out[f"hit@{k}"] = _mean([r["hit_at"][str(k)] for r in scored])
        out[f"recall@{k}"] = _mean([r["recall_at"][str(k)] for r in scored])
        out[f"hit@{k}_all_attempts"] = _mean([False if r.get("error") else r["hit_at"][str(k)] for r in attempted])
        out[f"recall@{k}_all_attempts"] = _mean([0.0 if r.get("error") else r["recall_at"][str(k)] for r in attempted])
    for k in MRR_KS:
        out[f"mrr@{k}"] = _mean([r["rr_at"][str(k)] for r in scored])
    out[f"ndcg@{NDCG_K}"] = _mean([r[f"ndcg@{NDCG_K}"] for r in scored])
    page_scored = [r for r in scored if r.get(f"page_ndcg@{NDCG_K}") is not None]
    out[f"page_ndcg@{NDCG_K}"] = _mean([r[f"page_ndcg@{NDCG_K}"] for r in page_scored])
    out["n_page_ndcg_scored"] = len(page_scored)
    for suffix, values in (("", lat), ("_all_attempts", lat_all)):
        out[f"latency_avg_ms{suffix}"] = round(float(np.mean(values)), 1) if values else None
        out[f"latency_p50_ms{suffix}"] = round(percentile(values, 50), 1) if values else None
        out[f"latency_p95_ms{suffix}"] = round(percentile(values, 95), 1) if values else None
    context_scored = [r for r in results if not r.get("error") and r.get("context_page_hit") is not None]
    out["n_context_page_scored"] = len(context_scored)
    out["context_page_hit_rate"] = _mean([r["context_page_hit"] for r in context_scored])
    out["context_page_recall_avg"] = _mean([r["context_page_recall"] for r in context_scored])
    annotated = [r for r in results if r.get("context_n_evidence_units", 0) > 0]
    evidence_scored = [r for r in annotated if not r.get("error") and r.get("context_evidence_unit_recall") is not None]
    out["n_context_evidence_scored"] = len(evidence_scored)
    out["context_evidence_unit_recall_avg"] = _mean([r["context_evidence_unit_recall"] for r in evidence_scored])
    out["context_evidence_complete_rate"] = _mean([r["context_evidence_complete"] for r in evidence_scored])
    out["context_evidence_complete_rate_all_attempts"] = _mean([
        bool(r.get("context_evidence_complete")) and not r.get("error") for r in annotated])
    gen = [r for r in results if r.get("answer") is not None and not r.get("error")]
    out["n_generation_completed"] = len(gen)
    if gen:
        out["input_tokens_avg"] = round(float(np.mean([r.get("input_tokens", 0) for r in gen])), 1)
        out["output_tokens_avg"] = round(float(np.mean([r.get("output_tokens", 0) for r in gen])), 1)
        costs = [r["cost_usd"] for r in gen if r.get("cost_usd") is not None]
        out["cost_avg_usd"] = round(float(np.mean(costs)), 6) if costs else None
        out["citation_valid_rate"] = _rate(sum(r.get("validation_status") == "valid" for r in gen), len(gen))
        full = [r for r in gen if answerability(r) == "full"]
        absent = [r for r in gen if answerability(r) == "absent"]
        partial = [r for r in gen if answerability(r) == "partial"]
        premise = [r for r in gen if answerability(r) == "false_premise"]
        out.update(n_answerable_generation=len(full), n_unanswerable_generation=len(absent),
                   n_partial_source_generation=len(partial), n_false_premise_generation=len(premise))
        unsupported = set(UNSUPPORTED_STATUSES) | {"model_mismatch"}
        out["unsupported_answer_rate"] = _rate(sum(r.get("validation_status") in unsupported for r in full), len(full))
        out["model_mismatch_rate"] = _rate(sum(r.get("validation_status") == "model_mismatch" for r in gen), len(gen))
        out["abstention_on_answerable_rate"] = _rate(sum(_declared(r) for r in full), len(full))
        out["abstain_rate_unanswerable"] = _rate(sum(_declared(r) for r in absent), len(absent))
        out["abstention_rate_partial_source"] = _rate(sum(_declared(r) for r in partial), len(partial))
        # A declaration alone cannot distinguish a partial answer from total refusal.
        reviewed = [r for r in gen if r.get("response_judgement") in ("answered", "partial", "abstained")]
        reviewed_full = [r for r in reviewed if answerability(r) == "full"]
        reviewed_absent = [r for r in reviewed if answerability(r) == "absent"]
        out["n_response_behaviors_judged"] = len(reviewed)
        out["n_answerable_behaviors_judged"] = len(reviewed_full)
        out["n_unanswerable_behaviors_judged"] = len(reviewed_absent)
        out["false_abstention_rate"] = _rate(sum(r["response_judgement"] == "abstained" for r in reviewed_full), len(reviewed_full))
        out["correct_abstention_rate"] = _rate(sum(r["response_judgement"] == "abstained" for r in reviewed_absent), len(reviewed_absent))
        out["partial_answer_rate"] = _rate(sum(r["response_judgement"] == "partial" for r in reviewed), len(reviewed))
        judged = [r for r in gen if r.get("answer_correct") is not None]
        out["answer_accuracy"] = _rate(sum(bool(r["answer_correct"]) for r in judged), len(judged))
        out["n_answers_judged"] = len(judged)
        out["answer_judgement_coverage"] = _rate(len(judged), len(gen))
    return out
