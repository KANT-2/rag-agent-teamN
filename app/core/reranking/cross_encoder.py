"""Cross-encoder Re-ranking.

Bi-encoder(임베딩) 는 질문과 문서를 '따로' 벡터화해 비교한다 → 빠르지만 세밀한 상호작용을 놓친다.
Cross-encoder 는 [질문, 문서] 쌍을 '함께' 모델에 넣어 관련도 점수를 직접 계산한다 → 정확하지만 느리다.
그래서 1차 검색으로 후보 candidate_k 개를 뽑고, 그 후보만 Cross-encoder 로 다시 정렬한다.

중요: 후보 안에 정답 근거가 없으면 Re-ranking 으로도 찾을 수 없다 (Recall 상한 = 1차 검색 Recall@candidate_k).
"""
from __future__ import annotations

from functools import lru_cache

from app.schemas.models import RerankResult
from app.cancellation import checkpoint
from app.workers.execution import encoder_operation


@lru_cache(maxsize=2)
def load_model(model_name: str):
    with encoder_operation('cross_encoder.load'):
        from sentence_transformers import CrossEncoder
        return CrossEncoder(model_name, max_length=512)


def rerank(query: str, candidates: list[tuple[str, str]], model_name: str) -> list[RerankResult]:
    """candidates: [(chunk_id, text)] (기존 순위순). 반환: 새 순위순 RerankResult."""
    if not candidates:
        return []
    checkpoint()
    model = load_model(model_name)
    checkpoint()
    scores = []
    # Small batches bound cancellation latency and peak inference memory.
    for start in range(0, len(candidates), 8):
        checkpoint()
        with encoder_operation('cross_encoder.predict'):
            batch = [(query, text) for _, text in candidates[start:start + 8]]
            scores.extend(model.predict(batch, batch_size=8, show_progress_bar=False))
        checkpoint()
    order = sorted(range(len(candidates)), key=lambda i: (-float(scores[i]), i))
    return [RerankResult(chunk_id=candidates[i][0], original_rank=i + 1, rerank_score=float(scores[i]),
                         new_rank=new, rank_change=(i + 1) - new) for new, i in enumerate(order, start=1)]
