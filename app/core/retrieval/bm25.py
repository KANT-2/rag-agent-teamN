"""BM25 (직접 구현).

            Σ  IDF(t) · tf(t,d) · (k1 + 1)
score(q,d) = t∈q ─────────────────────────────────────────────
                  tf(t,d) + k1 · (1 − b + b · |d| / avgdl)

- tf(t,d): 문서 d 에서 단어 t 의 등장 횟수
- |d|    : 문서 길이(토큰 수), avgdl: 전체 평균 길이
- k1     : tf 포화 정도 (클수록 반복 등장에 더 많은 점수). 보통 1.2~2.0
- b      : 길이 정규화 강도 (0 = 길이 무시, 1 = 완전 정규화). 보통 0.75

IDF 변형
- lucene (기본): IDF = ln(1 + (N − df + 0.5) / (df + 0.5))   → 항상 양수
- okapi        : IDF = ln((N − df + 0.5) / (df + 0.5))       → df > N/2 이면 음수 (rank_bm25 BM25Okapi 와 동일, epsilon 처리 제외)

계산 예) N=4, df=1, tf=2, |d|=10, avgdl=10, k1=1.5, b=0.75
  IDF = ln(1 + 3.5/1.5) = ln(3.333) = 1.204
  tf 부분 = 2·2.5 / (2 + 1.5·1) = 5 / 3.5 = 1.429
  score = 1.204 × 1.429 = 1.720

질문 토큰이 중복되면(예: "용지 용지") 각 등장마다 더한다 (rank_bm25 와 동일한 관례).
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class BM25Index:
    doc_ids: list[str]
    doc_tokens: list[list[str]]
    k1: float = 1.5
    b: float = 0.75
    idf_variant: str = "lucene"
    tf: list[Counter] = field(init=False)
    df: Counter = field(init=False)
    doc_len: list[int] = field(init=False)
    avgdl: float = field(init=False)

    def __post_init__(self) -> None:
        self.tf = [Counter(toks) for toks in self.doc_tokens]
        self.doc_len = [len(t) for t in self.doc_tokens]
        self.avgdl = (sum(self.doc_len) / len(self.doc_len)) if self.doc_len else 0.0
        self.df = Counter()
        for c in self.tf:
            self.df.update(c.keys())

    @property
    def n_docs(self) -> int:
        return len(self.doc_ids)

    def idf(self, term: str) -> float:
        n, df = self.n_docs, self.df.get(term, 0)
        if self.idf_variant == "okapi":
            return math.log((n - df + 0.5) / (df + 0.5))
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def term_score(self, term: str, i: int) -> float:
        tf = self.tf[i].get(term, 0)
        if tf == 0:
            return 0.0
        norm = self.k1 * (1 - self.b + self.b * self.doc_len[i] / (self.avgdl or 1.0))
        return self.idf(term) * tf * (self.k1 + 1) / (tf + norm)

    def score(self, query_tokens: list[str], i: int) -> float:
        return sum(self.term_score(t, i) for t in query_tokens)

    def search(self, query_tokens: list[str], top_k: int, allowed: set[int] | None = None) -> list[dict]:
        """반환: [{chunk_id, score, idx, contributions: {term: {tf, idf, score}}, doc_len}]"""
        # 질문 단어가 하나라도 등장한 문서만 후보 (나머지는 0점)
        cand: set[int] = set()
        qset = set(query_tokens)
        for i, c in enumerate(self.tf):
            if (allowed is None or i in allowed) and not qset.isdisjoint(c.keys()):
                cand.add(i)
        scored = sorted(((self.score(query_tokens, i), i) for i in cand), key=lambda x: (-x[0], x[1]))[:top_k]
        out = []
        for s, i in scored:
            contrib = {}
            for t in qset:
                tf = self.tf[i].get(t, 0)
                if tf:
                    contrib[t] = {"tf": tf, "idf": round(self.idf(t), 4),
                                  "score": round(self.term_score(t, i) * query_tokens.count(t), 4)}
            out.append({"chunk_id": self.doc_ids[i], "score": s, "idx": i, "doc_len": self.doc_len[i],
                        "contributions": dict(sorted(contrib.items(), key=lambda kv: -kv[1]["score"]))})
        return out

    def query_term_stats(self, query_tokens: list[str]) -> list[dict]:
        return [{"term": t, "df": self.df.get(t, 0), "idf": round(self.idf(t), 4)} for t in dict.fromkeys(query_tokens)]
