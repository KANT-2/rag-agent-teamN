"""공급자 범위 캐시 키: provider_scoped 연산자의 결과는 실행 키·주소마다 따로 캐시한다.

실행기(질문 임베딩·문서 임베딩·인덱스 표현·연산자 호출 캐시)가 모두 이 함수 하나로 범위를 붙인다.
연산자 이름을 보지 않고 연산자가 선언한 성질(Operator.provider_scoped)만 본다.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.config import get_settings
from app.operators import Operator


def provider_scope(op: Operator, params: BaseModel, openai_api_key: str | None) -> tuple[Any, ...]:
    """캐시 키 재료 끝에 붙일 것: 범위를 따르는 연산자면 ((주소, 키 해시),), 아니면 ()."""
    if not op.is_provider_scoped(params):
        return ()
    return (get_settings().openai_cache_scope(openai_api_key),)
