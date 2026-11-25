"""One scoring path for live experiments and read-only saved-run evaluation."""
from __future__ import annotations

from typing import Any

from app.evaluation import metrics
from app.evaluation.annotations import answerability
from app.evaluation.evidence import score_evidence
from app.schemas.models import EvaluationCase


def score_output(case: EvaluationCase, out: dict[str, Any], *, repeat: int = 0,
                 fallback_latency_ms: float = 0.0) -> dict[str, Any]:
    gold = {(case.gold_source_file, p) for p in case.gold_pdf_pages} if case.gold_source_file else set()
    units = getattr(case, "gold_evidence_units", [])
    full_retrieval = out.get("retrieval", [])
    retrieved = [{k: r.get(k) for k in ("chunk_id", "source_file", "pdf_pages", "rank")} for r in full_retrieval]
    generation, validation = out.get("generation") or {}, out.get("validation") or {}
    return {
        "question_id": case.question_id, "repeat": repeat, "run_id": out.get("run_id"), "trace_id": out.get("trace_id"),
        "question": case.question, "category": case.question_category, "answerable": case.answerable,
        "corpus_answerability": answerability(case), "has_gold": bool(gold), "gold_pages": sorted(gold),
        "retrieved": retrieved, **metrics.score_retrieval(retrieved, gold),
        **{f"retrieval_{k}": v for k, v in score_evidence(full_retrieval, units).items()},
        **metrics.score_context(out.get("context", []), gold, units, evaluated="context" in out),
        "answer": generation.get("answer"), "final_answer": out.get("final_answer"),
        "reference_answer": case.reference_answer, "validation_status": validation.get("status"),
        "declared_insufficient": bool(validation.get("declared_insufficient") or validation.get("status") == "insufficient_evidence"),
        "answer_correct": None, "response_judgement": None,
        "latency_ms": out.get("total_ms", fallback_latency_ms),
        "input_tokens": generation.get("input_tokens", 0), "output_tokens": generation.get("output_tokens", 0),
        "cost_usd": generation.get("cost_usd"), "error": out.get("error"),
    }
