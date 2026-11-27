"""질문 처리 연산자 (slot="query"). fn(q: SearchQuery, p, ctx) → SearchQuery. 위에서부터 차례로 적용."""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from app.core.parsing.models_detect import find_models_in_query
from app.operators import operator
from app.schemas.models import SearchQuery


class NormalizeParams(BaseModel):
    lowercase: bool = Field(False, title="소문자로", description="영문을 소문자로 바꿉니다 (BM25 토큰이 달라질 수 있음).")


@operator("query", "normalize", "공백 정리", NormalizeParams, "연속 공백·줄바꿈을 한 칸으로 줄입니다.")
def normalize(q: SearchQuery, p: NormalizeParams, ctx: Any) -> SearchQuery:
    text = re.sub(r"\s+", " ", q.normalized).strip()
    return q.model_copy(update={"normalized": text.lower() if p.lowercase else text})


@operator("query", "detect_models", "모델명 찾기", None,
          "질문에서 제품 모델명을 찾습니다. 검색 단계의 '모델명 필터'가 켜져 있으면 그 모델의 청크만 찾습니다.")
def detect_models(q: SearchQuery, p: BaseModel, ctx: Any) -> SearchQuery:
    known = ctx.idx.known_models
    detected = find_models_in_query(q.normalized, known)
    # 인덱스에 없는 모델명은 필터로 쓰지 않는다 (필터 결과가 0건이 되는 것을 방지하고 기록)
    return q.model_copy(update={"detected_models": detected, "model_filter": [m for m in detected if m in known]})


class RegexReplaceParams(BaseModel):
    pattern: str = Field(..., title="찾을 정규식")
    replace: str = Field("", title="바꿀 문자열")


@operator("query", "regex_replace", "정규식 치환", RegexReplaceParams, "질문에서 정규식에 맞는 부분을 바꿉니다 (예: 높임말 꼬리 제거).")
def regex_replace(q: SearchQuery, p: RegexReplaceParams, ctx: Any) -> SearchQuery:
    return q.model_copy(update={"normalized": re.sub(p.pattern, p.replace, q.normalized).strip()})
