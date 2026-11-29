"""Stored answer judgements, prompt labels and measured question populations."""
from functools import lru_cache

from app.records.files import iter_jsonl


def judgement(row: dict) -> tuple[bool | None, str | None]:
    review = row.get("semantic_review")
    review = review if isinstance(review, dict) else {}
    correct = row.get("answer_correct")
    if not isinstance(correct, bool):
        correct = review.get("correct")
    return correct if isinstance(correct, bool) else None, review.get("reason")


@lru_cache(maxsize=8)
def prompt_labels(path: str) -> dict:
    # C1 is a prompt label. Its chunk can differ from the first retrieval hit.
    labels = {}
    for row in iter_jsonl(path):
        mapping = (row.get("output") or {}).get("labels")
        if isinstance(mapping, dict):
            labels[row.get("question_id"), row.get("repeat") or 0] = {
                label: chunk for label, chunk in mapping.items() if isinstance(chunk, str)}
    return labels


@lru_cache(maxsize=32)
def metric_samples(path: str) -> tuple[int, dict]:
    total = scored = complete = hit_scored = hits = 0
    generated = valid = judged = correct = timed = 0
    for row in iter_jsonl(path):
        total += 1
        if row.get("error"):
            continue
        timed += row.get("latency_ms") is not None
        value = row.get("context_evidence_complete")
        if isinstance(value, bool):
            scored += 1
            complete += value
        hit_at = row.get("hit_at")
        hit = hit_at.get("5") if isinstance(hit_at, dict) else None
        if row.get("has_gold") and hit in (True, False):
            hit_scored += 1
            hits += int(hit)
        if row.get("answer") is not None:
            generated += 1
            valid += row.get("validation_status") == "valid"
            grade, _ = judgement(row)
            if grade is not None:
                judged += 1
                correct += grade
    return total, {"context_evidence_complete_rate": (complete, scored), "hit@5": (hits, hit_scored),
                   "answer_accuracy": (correct, judged), "citation_valid_rate": (valid, generated),
                   "latency_p50_ms": (None, timed)}


def context_coverage(path: str) -> dict:
    total, samples = metric_samples(path)
    complete, scored = samples["context_evidence_complete_rate"]
    return {"complete": complete, "scored": scored, "total": total}


@lru_cache(maxsize=16)
def positions(path: str) -> dict:
    return {(row.get("question_id"), row.get("repeat") or 0): i for i, row in enumerate(iter_jsonl(path))}
