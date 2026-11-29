"""Stored answer judgements, prompt labels and the population behind context coverage."""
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
def context_coverage(path: str) -> dict:
    total = scored = complete = 0
    for row in iter_jsonl(path):
        total += 1
        value = row.get("context_evidence_complete")
        if isinstance(value, bool) and not row.get("error"):
            scored += 1
            complete += value
    return {"complete": complete, "scored": scored, "total": total}


@lru_cache(maxsize=16)
def positions(path: str) -> dict:
    return {(row.get("question_id"), row.get("repeat") or 0): i for i, row in enumerate(iter_jsonl(path))}
