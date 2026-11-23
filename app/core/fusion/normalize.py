"""점수 정규화 (척도가 다른 점수를 합치거나 섞을 때)."""
from __future__ import annotations


def minmax(scores: list[float]) -> list[float]:
    """최저 0, 최고 1 로 맞춘다. 모두 같으면 모두 1."""
    if not scores:
        return []
    lo, hi = min(scores), max(scores)
    return [(s - lo) / (hi - lo) if hi > lo else 1.0 for s in scores]


def zscore(scores: list[float]) -> list[float]:
    if not scores:
        return []
    mean = sum(scores) / len(scores)
    sd = (sum((s - mean) ** 2 for s in scores) / len(scores)) ** 0.5 or 1.0
    return [(s - mean) / sd for s in scores]
