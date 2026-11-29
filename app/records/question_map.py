"""Compact, immutable question projections shared by charts, lists and comparisons."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import NamedTuple

from app.records import store
from app.records.files import iter_jsonl
from app.records.question_views import judgement


class Sources(NamedTuple):
    results: str
    dataset: str | None


def sources(record: dict) -> Sources:
    def file(name):
        if name in record["manifest"]["files"]:
            return str(store.file_path(record["record_id"], name))
    return Sources(file("results.jsonl") or "", file("dataset.jsonl"))


def identity(row):
    return row.get("question_id"), row.get("repeat") or 0


def rank_band(rank):
    if rank is None:
        return "miss"
    if rank == 1:
        return "first"
    if rank <= 5:
        return "top5"
    return "top10" if rank <= 10 else "later"


def _coverage(row):
    complete = row.get("context_evidence_complete")
    if row.get("error") or not isinstance(complete, bool):
        return "unknown"
    if complete:
        return "complete"
    matched = row.get("context_n_matched_evidence_units")
    if matched is None:
        matched = row.get("context_evidence_unit_recall")
    if matched is None:
        return "incomplete"  # Only the binary judgement was saved.
    return "partial" if matched > 0 else "unmet"


class Gold(NamedTuple):
    source_file: str
    page: int | None
    chunk_id: str | None


def _gold(row, case):
    pairs = row.get("gold_pages")
    if pairs is None:
        pairs = [(case.get("gold_source_file"), p) for p in case.get("gold_pdf_pages") or ()]
    pages = [Gold(p[0], p[1], None) for p in pairs
             if isinstance(p, (list, tuple)) and len(p) == 2 and p[0] and isinstance(p[1], int)]
    chunks = row.get("gold_chunk_ids", case.get("gold_chunk_ids")) or []
    return tuple(dict.fromkeys([*pages, *(Gold("", None, c) for c in chunks if isinstance(c, str))]))


@dataclass
class Case:
    item: dict
    gold: tuple[Gold, ...]


@lru_cache(maxsize=24)
def cases(src: Sources) -> dict:
    dataset = {r.get("question_id"): r for r in iter_jsonl(src.dataset)} if src.dataset else {}
    result = {}
    for position, row in enumerate(iter_jsonl(src.results) if src.results else ()):
        key = identity(row)
        case = dataset.get(key[0], {})
        output = row["output"] if isinstance(row.get("output"), dict) else {}
        gold = _gold(row, case)
        rank = row.get("first_gold_rank")
        scored = not row.get("error") and "first_gold_rank" in row and (row.get("has_gold") or gold or rank)
        correct = judgement(row)[0]
        item = {"position": position, "question_id": key[0], "repeat": key[1],
                "question": row.get("question") or output.get("question") or case.get("question"),
                "cohort": row.get("cohort") or case.get("cohort"), "rank": rank,
                "rank_band": rank_band(rank) if scored else "unknown",
                "grade": "unknown" if correct is None else "correct" if correct else "wrong",
                "coverage": _coverage(row)}
        result[key] = Case(item, gold)
    return result


def _transitions(before, after):
    answer = rank = "unknown"
    if before:
        if "unknown" not in (before["grade"], after["grade"]):
            if before["grade"] == after["grade"]:
                answer = "kept_correct" if after["grade"] == "correct" else "kept_wrong"
            else:
                answer = "corrected" if after["grade"] == "correct" else "answer_regressed"
        if "unknown" not in (before["rank_band"], after["rank_band"]):
            a, b = before["rank"], after["rank"]
            if a == b:
                rank = "same"
            else:
                rank = "improved" if b is not None and (a is None or b < a) else "regressed"
    return {"common": before is not None, "before_rank": before and before["rank"],
            "before_rank_band": before["rank_band"] if before else "unknown",
            "answer_change": answer, "rank_change": rank}


@lru_cache(maxsize=24)
def snapshot(src: Sources, baseline: Sources | None = None) -> dict:
    previous = cases(baseline) if baseline else {}
    items = []
    modes = ["rank_band", "grade", "coverage"]
    if baseline:
        modes += ["answer_change", "rank_change"]
    for key, case in cases(src).items():
        item = case.item
        if baseline:
            before = previous.get(key)
            item = {**item, **_transitions(before.item if before else None, item)}
        items.append(item)
    counts = {mode: dict(Counter(r[mode] for r in items)) for mode in modes}
    common = [r for r in items if r.get("common")]
    return {"items": items, "total": len(items), "counts": counts, "common": len(common),
            "common_counts": {mode: dict(Counter(r[mode] for r in common)) for mode in modes if baseline}}
