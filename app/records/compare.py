"""Compare two records: config, metrics and per-question changes. Reproduction uses the same comparison
with a verdict: retrieval must match exactly, generated-answer metrics within a tolerance."""
from __future__ import annotations

from typing import Any, Iterable
from functools import lru_cache
import json

import yaml

from app.records.question_views import judgement

# Latency, tokens and cost legitimately differ between machines and runs.
VOLATILE_PREFIXES = ("latency_", "warmup_ms", "cache", "input_tokens", "output_tokens", "cost_")
# Metrics computed after the LLM call. They may move when the model is not deterministic.
GENERATION_KEYS = {"citation_valid_rate", "unsupported_answer_rate", "model_mismatch_rate",
                   "abstention_on_answerable_rate", "abstain_rate_unanswerable", "abstention_rate_partial_source",
                   "false_abstention_rate", "correct_abstention_rate", "partial_answer_rate", "answer_accuracy",
                   "n_generation_completed", "n_answers_judged", "answer_judgement_coverage",
                   "n_response_behaviors_judged", "n_answerable_behaviors_judged", "n_unanswerable_behaviors_judged",
                   "n_answerable_generation", "n_unanswerable_generation", "n_partial_source_generation",
                   "n_false_premise_generation"}
DEFAULT_TOLERANCE = 0.05


def _numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def volatile(key: str) -> bool:
    return key.startswith(VOLATILE_PREFIXES)


def metric_deltas(a: dict[str, Any], b: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for key in sorted(set(a) | set(b)):
        x, y = a.get(key), b.get(key)
        if _numeric(x) or _numeric(y):
            out[key] = {"a": x, "b": y, "delta": round(y - x, 6) if _numeric(x) and _numeric(y) else None}
    return out


def config_diff(a_yaml: str | None, b_yaml: str | None) -> dict[str, list]:
    from app.experiments.runner import diff_config
    if a_yaml is None or b_yaml is None:
        return {}
    return diff_config(yaml.safe_load(a_yaml) or {}, yaml.safe_load(b_yaml) or {})


def settings_comparison(a_yaml: str | None, b_yaml: str | None) -> dict:
    return {"config": config_diff(a_yaml, b_yaml),
            "config_available": {"a": bool(a_yaml and a_yaml.strip()), "b": bool(b_yaml and b_yaml.strip())}}


def _key(row: dict[str, Any]) -> tuple[str, int]:
    return row["question_id"], int(row.get("repeat") or 0)


def _chunks(row: dict[str, Any]) -> list[str]:
    return [r.get("chunk_id") for r in row.get("retrieved") or []]


def question_changes(a_rows: Iterable[dict[str, Any]], b_rows: Iterable[dict[str, Any]], *, limit: int = 500, include_judgements: bool = False) -> dict[str, Any]:
    a = {_key(r): r for r in a_rows}
    b = {_key(r): r for r in b_rows}
    changes, counts = [], {"improved": 0, "regressed": 0, "retrieval_changed": 0, "answer_changed": 0,
                           "only_a": len(set(a) - set(b)), "only_b": len(set(b) - set(a))}
    if include_judgements:
        counts.update(corrected=0, answer_regressed=0)
    for key in sorted(set(a) & set(b)):
        x, y = a[key], b[key]
        rank_a, rank_b = x.get("first_gold_rank"), y.get("first_gold_rank")
        retrieval_changed = _chunks(x) != _chunks(y)
        answer_changed = (x.get("final_answer") or x.get("answer")) != (y.get("final_answer") or y.get("answer"))
        direction = None
        if rank_a != rank_b and (x.get("has_gold") or y.get("has_gold")):
            better = rank_b is not None and (rank_a is None or rank_b < rank_a)
            direction = "improved" if better else "regressed"
            counts[direction] += 1
        counts["retrieval_changed"] += retrieval_changed
        counts["answer_changed"] += answer_changed
        transition = None
        if include_judgements:
            before, after = judgement(x)[0], judgement(y)[0]
            if before is not None and after is not None and before != after:
                transition = "corrected" if after else "answer_regressed"
                counts[transition] += 1
        if direction or retrieval_changed or answer_changed or transition:
            changes.append({"question_id": key[0], "repeat": key[1], "question": y.get("question") or x.get("question"),
                            "first_gold_rank": [rank_a, rank_b], "direction": direction,
                            **({"answer_transition": transition} if include_judgements else {}),
                            "retrieval_changed": retrieval_changed, "answer_changed": answer_changed,
                            "validation_status": [x.get("validation_status"), y.get("validation_status")]})
    return {"counts": counts, "changes": changes[:limit], "truncated": len(changes) > limit}


def reproduction_verdict(original: dict[str, Any], replay: dict[str, Any], a_rows: list[dict[str, Any]],
                         b_rows: list[dict[str, Any]], *, tolerance: float = DEFAULT_TOLERANCE) -> dict[str, Any]:
    """reproduced: every retrieval metric and every question's retrieved chunks are identical, and generation
    metrics are within `tolerance`. Otherwise diverged, with the reasons."""
    reasons = []
    deltas = metric_deltas(original, replay)
    for key, d in deltas.items():
        if volatile(key) or d["delta"] is None or d["delta"] == 0:
            continue
        if key in GENERATION_KEYS:
            if abs(d["delta"]) > tolerance and not key.startswith("n_"):
                reasons.append(f"{key}: {d['a']} → {d['b']} (허용 오차 {tolerance})")
        else:
            reasons.append(f"{key}: {d['a']} → {d['b']}")
    questions = question_changes(a_rows, b_rows)
    if questions["counts"]["retrieval_changed"]:
        reasons.append(f"검색 결과가 바뀐 문항 {questions['counts']['retrieval_changed']}개")
    if questions["counts"]["only_a"] or questions["counts"]["only_b"]:
        reasons.append(f"한쪽에만 있는 문항: 원본 {questions['counts']['only_a']}개, 재현 {questions['counts']['only_b']}개")
    return {"status": "diverged" if reasons else "reproduced", "reasons": reasons, "tolerance": tolerance,
            "metrics": {k: v for k, v in deltas.items() if not volatile(k)}, "questions": questions}


@lru_cache(maxsize=16)
def file_question_changes(a_path: str | None, b_path: str | None, include_judgements: bool = False) -> dict[str, Any]:
    """Compute a stable, small change snapshot once per pair of immutable artifact blobs."""
    def read(path):
        if path is None:return []
        with open(path,encoding='utf-8-sig') as stream:
            return [json.loads(line) for line in stream if line.strip()]
    a_rows,b_rows=read(a_path),read(b_path)
    result=question_changes(a_rows,b_rows,limit=max(len(a_rows),len(b_rows)), include_judgements=include_judgements)
    a,b={_key(row):row for row in a_rows},{_key(row):row for row in b_rows}
    for change in result['changes']:
        key=(change['question_id'],change['repeat'])
        change['has_gold']=[bool(a[key].get('has_gold')),bool(b[key].get('has_gold'))]
    return {**result,'total':len(result['changes']),'common':len(set(a)&set(b))}
