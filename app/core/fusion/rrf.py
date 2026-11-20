"""Reciprocal Rank Fusion (Cormack, Clarke & Büttcher, SIGIR 2009).

    RRF(d) = Σ_r  w_r / (k + rank_r(d))

- rank_r(d): 검색기 r 에서 문서 d 의 순위 (1부터). 결과에 없으면 해당 항은 0.
- k: 상위 순위의 영향력을 완화하는 상수 (논문 기본값 60). k 가 작을수록 1위와 10위의 차이가 커진다.
- w_r: 검색기별 가중치 (기본 1.0, 원 논문에는 없는 확장).

점수(코사인 vs BM25)의 스케일이 달라도 '순위'만 사용하므로 별도의 정규화가 필요 없다.

계산 예) k=60, 청크 A 가 Dense 1위·BM25 3위, 청크 B 가 BM25 1위만
  A = 1/61 + 1/63 = 0.01639 + 0.01587 = 0.03227
  B = 1/61                 = 0.01639
  → 두 검색기 모두에서 상위권인 A 가 1위.
"""
from __future__ import annotations


def rrf_fuse(ranked_lists: dict[str, list[str]], k: int = 60, weights: dict[str, float] | None = None,
             top_k: int | None = None) -> list[dict]:
    """ranked_lists: {"dense": [chunk_id, ...], "bm25": [...]} (각 리스트는 순위순, 중복 없어야 함)

    반환: [{chunk_id, rrf_score, ranks: {method: rank|None}, contributions: {method: 값}, final_rank}]
    """
    weights = weights or {}
    scores: dict[str, float] = {}
    ranks: dict[str, dict[str, int | None]] = {}
    contrib: dict[str, dict[str, float]] = {}
    methods = list(ranked_lists)
    for method, ids in ranked_lists.items():
        seen: set[str] = set()
        w = weights.get(method, 1.0)
        for rank, cid in enumerate(ids, start=1):
            if cid in seen:  # 같은 검색기에서 중복 등장 시 첫 순위만 사용
                continue
            seen.add(cid)
            c = w / (k + rank)
            scores[cid] = scores.get(cid, 0.0) + c
            ranks.setdefault(cid, {m: None for m in methods})[method] = rank
            contrib.setdefault(cid, {})[method] = c
    # 동점이면 더 좋은 최고 순위 → chunk_id 순 (결정적)
    order = sorted(scores, key=lambda cid: (-scores[cid], min(r for r in ranks[cid].values() if r), cid))
    if top_k is not None:
        order = order[:top_k]
    return [{"chunk_id": cid, "rrf_score": scores[cid], "ranks": ranks[cid], "contributions": contrib[cid],
             "final_rank": i} for i, cid in enumerate(order, start=1)]
