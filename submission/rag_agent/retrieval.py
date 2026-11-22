"""검색 세 가지 구성 (발제문 STEP 3).

A. vector : 임베딩 코사인 유사도
B. hybrid : BM25 + Vector 를 RRF(k=60)로 결합
C. rerank : B 의 후보를 LLM 이 질문과의 관련도로 다시 정렬

공통: 질문에 대상 모델이 있으면 그 모델이 [적용 모델]에 들어 있는 조각만 후보로 쓴다.
모델이 2개 이상이면 모델마다 따로 찾아서 합친다 (한쪽 모델 조각만 올라오는 것 방지).
"""

import json
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from rank_bm25 import BM25Okapi

from .config import INDEX_DIR, RRF_K, SEARCH_K, TARGET_MODELS
from .tokenize_ko import tokenize


@dataclass
class Hit:
    idx: int
    score: float


@dataclass
class RetrievalResult:
    mode: str
    hits: list[Hit]  # 최종 순서
    trace: dict = field(default_factory=dict)  # 단계별 후보·점수 (로그용)


class Index:
    def __init__(self, index_dir=INDEX_DIR):
        with (index_dir / "chunks.jsonl").open(encoding="utf-8") as f:
            self.chunks = [json.loads(line) for line in f]
        self.emb = np.load(index_dir / "embeddings.npy")
        tokens = json.loads((index_dir / "bm25_tokens.json").read_text(encoding="utf-8"))
        self.bm25 = BM25Okapi(tokens)
        self.meta = json.loads((index_dir / "meta.json").read_text(encoding="utf-8"))
        self._models = [set(c["applicable_models"]) for c in self.chunks]
        if len(self.chunks) != self.emb.shape[0]:
            raise RuntimeError("chunks.jsonl 과 embeddings.npy 개수가 다릅니다. build_index.py 를 다시 실행하세요.")

    def mask(self, models: list[str] | None) -> np.ndarray:
        if not models:
            return np.ones(len(self.chunks), dtype=bool)
        wanted = set(models)
        return np.array([bool(m & wanted) for m in self._models])

    def vector(self, qvec: np.ndarray, mask: np.ndarray, k: int) -> list[Hit]:
        scores = np.where(mask, self.emb @ qvec, -np.inf)
        top = np.argsort(-scores)[:k]
        return [Hit(int(i), float(scores[i])) for i in top if np.isfinite(scores[i])]

    def keyword(self, qtokens: list[str], mask: np.ndarray, k: int) -> list[Hit]:
        scores = np.where(mask, self.bm25.get_scores(qtokens), -np.inf)
        top = np.argsort(-scores)[:k]
        return [Hit(int(i), float(scores[i])) for i in top if np.isfinite(scores[i]) and scores[i] > 0]


@lru_cache(maxsize=1)
def get_index() -> Index:
    return Index()


def rrf(lists: list[list[Hit]], k: int = RRF_K) -> list[Hit]:
    fused: dict[int, float] = {}
    for hits in lists:
        for rank, h in enumerate(hits):
            fused[h.idx] = fused.get(h.idx, 0.0) + 1.0 / (k + rank + 1)
    return [Hit(i, s) for i, s in sorted(fused.items(), key=lambda x: -x[1])]


def _short(hits: list[Hit], index: Index, n: int = 20) -> list[list]:
    return [[index.chunks[h.idx]["chunk_id"], round(h.score, 4)] for h in hits[:n]]


def retrieve(question: str, qvec: np.ndarray, models: list[str], mode: str = "hybrid", k: int = SEARCH_K) -> RetrievalResult:
    index = get_index()
    groups = [[m] for m in models] if len(models) >= 2 else [models]
    trace: dict = {}

    vec_lists = [index.vector(qvec, index.mask(g), k) for g in groups]
    if mode == "vector":
        hits = vec_lists[0] if len(vec_lists) == 1 else rrf(vec_lists)
        trace["vector"] = _short(hits, index)
        return RetrievalResult("vector", hits[:k], trace)

    qtokens = tokenize(question)
    kw_lists = [index.keyword(qtokens, index.mask(g), k) for g in groups]
    fused = rrf(vec_lists + kw_lists)[:k]
    trace["vector"] = _short(vec_lists[0], index)
    trace["bm25"] = _short(kw_lists[0], index)
    trace["hybrid"] = _short(fused, index)
    return RetrievalResult("hybrid", fused, trace)


def retrieve_cross(question: str, qvec: np.ndarray, models: list[str], n: int) -> list[Hit]:
    """EXP-003: 질문 모델과 같은 설명서에서, 질문 모델이 적용 모델에 '없는' 조각 중 관련도 상위 n개.

    "이 기능은 다른 모델 전용이라 질문 모델에는 해당하지 않는다"의 근거를 대기 위해 쓴다.
    """
    if n <= 0 or not models:
        return []
    index = get_index()
    docs = {TARGET_MODELS[m] for m in models}
    wanted = set(models)
    mask = np.array([c["document_id"] in docs and not (set(c["applicable_models"]) & wanted) for c in index.chunks])
    if not mask.any():
        return []
    fused = rrf([index.vector(qvec, mask, SEARCH_K), index.keyword(tokenize(question), mask, SEARCH_K)])
    return fused[:n]


def chunk(i: int) -> dict:
    return get_index().chunks[i]
