"""Retrieve a single top-k list by interpolating two representations of the same passages."""
from __future__ import annotations

import numpy as np
from pydantic import Field

from app.operators import operator
from app.operators.retrieve_ops import RetrieverParams


class InterpolationParams(RetrieverParams):
    second_index: str = Field(min_length=1, title="두 번째 벡터 인덱스", json_schema_extra={"x-ref": "index"})
    second_weight: float = Field(0.5, ge=0, le=1, title="두 번째 코사인 점수의 비중")


@operator("retrieve", "interpolate_dense", "두 색인 표현의 코사인 점수 결합", InterpolationParams,
          "같은 청크와 질문 임베딩을 쓰는 두 색인의 코사인 점수를 합산한 뒤 한 번만 상위 후보를 선택합니다.",
          cache="retrieval", trace_name="dense_retrieval", needs_embedding=True)
def interpolate_dense(query, p: InterpolationParams, ctx):
    primary = ctx.idx.indexes[p.index]
    secondary = ctx.idx.indexes.get(p.second_index)
    if (secondary is None or primary.embedder is None or primary.embedder != secondary.embedder
            or primary.level != secondary.level or primary.position.keys() != secondary.position.keys()):
        raise ValueError("결합할 두 색인은 같은 청크 집합·계층과 임베딩 설정을 사용해야 합니다.")
    if any(row is None for row in primary.rows) or any(row is None for row in secondary.rows):
        raise ValueError("두 색인의 모든 청크에 벡터가 필요합니다.")

    target = np.asarray(ctx.query_vector(p.index), dtype=np.float32)
    norm = np.linalg.norm(target)
    if not norm or not np.isfinite(norm):
        raise ValueError("유효한 질문 벡터가 필요합니다.")
    cosines = ctx.idx.cosine_vectors @ (target / norm)
    allowed = ctx.allowed_positions(p.index)
    positions = range(len(primary.chunk_ids)) if allowed is None else sorted(allowed)
    ranked = []
    for position in positions:
        cid = primary.chunk_ids[position]
        row = primary.rows[position]
        other_row = secondary.rows[secondary.position[cid]]
        a, b = float(cosines[row]), float(cosines[other_row])
        score = (1.0 - p.second_weight) * a + p.second_weight * b
        ranked.append((score, cid, row, a, b))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    ctx.note["request"] = {"indexes": [p.index, p.second_index], "second_weight": p.second_weight,
                           "eligible": len(ranked), "exact": True}
    return [
        ctx.result(cid, score, rank, "interpolate_dense", {"first_cosine": a, "second_cosine": b},
                   index=p.index, vector_row=row)
        for rank, (score, cid, row, a, b) in enumerate(ranked[:p.top_k or ctx.top_k], 1)
    ]
