"""임베딩 연산자 (slot="embed"). fn(p, ctx) → Embedder (embed_passages / embed_query / name / dim).

로컬 모델(hash, sentence_transformers)은 같은 설정이면 한 번 만든 것을 다시 쓴다 (모델 로딩이 무겁다).
프로세스에는 최근에 쓴 LOCAL_EMBEDDER_CACHE 개만 들고 있는다.
OpenAI 는 실행 키가 요청마다 다를 수 있어 매번 만든다 (결과도 키·주소마다 따로 캐시: provider_scoped).
"""
from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import get_settings
from app.core.embedding.embedders import (
    HASH_EMBEDDING_DIM_MAX,
    OPENAI_EMBEDDING_BATCH_MAX,
    OPENAI_EMBEDDING_DIMENSIONS,
    OPENAI_FIXED_EMBEDDING_MODEL,
    Embedder,
    HashEmbedder,
    OpenAIEmbedder,
    SentenceTransformerEmbedder,
)
from app.operators import get, operator


def validate_openai_embedding(model: str, dim: int | None, batch_size: int) -> None:
    if batch_size > OPENAI_EMBEDDING_BATCH_MAX:
        raise ValueError(f"OpenAI 배치 크기는 1~{OPENAI_EMBEDDING_BATCH_MAX} 사이여야 합니다.")
    maximum = OPENAI_EMBEDDING_DIMENSIONS.get(model)
    if dim is not None and model == OPENAI_FIXED_EMBEDDING_MODEL and dim != maximum:
        raise ValueError(f"{model}의 출력 차원은 {maximum}으로 고정입니다.")
    if dim is not None and maximum is not None and dim > maximum:
        raise ValueError(f"{model}의 차원은 1~{maximum} 사이여야 합니다.")


class _Common(BaseModel):
    batch_size: int = Field(32, ge=1, title="배치 크기")
    normalize: bool = Field(True, title="벡터 정규화")


class STParams(_Common):
    model_config = ConfigDict(json_schema_extra={
        "x-embedding-dimensions": {name: {"fixed": dim} for name, dim in {
            "intfloat/multilingual-e5-small": 384, "intfloat/multilingual-e5-base": 768,
            "intfloat/multilingual-e5-large": 1024, "BAAI/bge-m3": 1024,
        }.items()},
        "x-embedding-dimension-note": "출력 차원은 모델에 고정됩니다. 배치 크기는 실행 장치의 메모리에 맞춰 조정하세요.",
    })
    model: str = Field("intfloat/multilingual-e5-small", title="모델", description="Hugging Face 모델 이름")
    query_prefix: str = Field("query: ", title="질문 접두어", description="e5 계열은 'query: '.")
    passage_prefix: str = Field("passage: ", title="문서 접두어", description="e5 계열은 'passage: '.")


class OpenAIParams(_Common):
    model_config = ConfigDict(json_schema_extra={
        "x-embedding-dimensions": {
            name: {"fixed": dim} if name == OPENAI_FIXED_EMBEDDING_MODEL else {"min": 1, "max": dim, "default": dim}
            for name, dim in OPENAI_EMBEDDING_DIMENSIONS.items()
        },
        "x-embedding-dimension-note": "직접 입력한 모델은 공급자 문서에서 지원 차원을 확인하세요.",
    })
    model: str = Field("text-embedding-3-small", title="모델")
    dim: int | None = Field(None, ge=1, title="차원", description="비우면 모델 기본값.")
    batch_size: int = Field(32, ge=1, le=OPENAI_EMBEDDING_BATCH_MAX, title="배치 크기")

    @model_validator(mode="after")
    def _model_limits(self) -> "OpenAIParams":
        validate_openai_embedding(self.model, self.dim, self.batch_size)
        return self


class HashParams(BaseModel):
    model: str = Field("hash", title="이름 (기록용)")
    dim: int | None = Field(None, ge=1, le=HASH_EMBEDDING_DIM_MAX, title="차원", description="비우면 256.")
    normalize: bool = Field(True, title="벡터 정규화")


def embed_key(op: str, params: dict[str, Any]) -> dict[str, Any]:
    """임베딩 캐시 키 재료. batch_size 는 결과를 바꾸지 않으므로 뺀다."""
    return {"op": op, "params": {k: v for k, v in params.items() if k != "batch_size"}}


LOCAL_EMBEDDER_CACHE = 4  # 프로세스에 들고 있을 로컬 임베더 수 (모델 하나가 수백 MB)


def get_embedder(op: str, params: dict[str, Any], *, openai_api_key: str | None = None) -> Embedder:
    """연산자 이름과 (검사를 거친) 파라미터로 임베더를 만든다. 웹 미리보기도 이 함수를 쓴다."""
    p = get("embed", op).parse(params)
    if isinstance(p, OpenAIParams):
        base_url, api_key = get_settings().openai_endpoint(openai_api_key)
        return OpenAIEmbedder(p.model, api_key=api_key, base_url=base_url, dim=p.dim, batch_size=p.batch_size,
                              normalize=p.normalize)
    return _local_embedder(op, p.model_dump_json())


@lru_cache(maxsize=LOCAL_EMBEDDER_CACHE)
def _local_embedder(op: str, params_json: str) -> Embedder:
    p = get("embed", op).parse(json.loads(params_json))
    if isinstance(p, STParams):
        return SentenceTransformerEmbedder(p.model, query_prefix=p.query_prefix, passage_prefix=p.passage_prefix,
                                           batch_size=p.batch_size, normalize=p.normalize)
    return HashEmbedder(p.dim, p.normalize)


@operator("embed", "sentence_transformers", "로컬 모델 (sentence-transformers)", STParams,
          "CPU/GPU 에서 돌리는 로컬 임베딩 모델.")
def st(p: STParams, ctx: Any = None) -> Embedder:
    return get_embedder("sentence_transformers", p.model_dump())


@operator("embed", "openai", "OpenAI API", OpenAIParams, "OpenAI Embeddings API. 키가 필요합니다.",
          provider_scoped=True)
def openai(p: OpenAIParams, ctx: Any = None) -> Embedder:
    return get_embedder("openai", p.model_dump(), openai_api_key=ctx.openai_api_key if ctx else None)


@operator("embed", "hash", "해시 · 테스트용, 의미 없음", HashParams, "글자 n-gram 해시. 의미는 모르고 키워드 겹침만 봅니다.")
def hash_(p: HashParams, ctx: Any = None) -> Embedder:
    return get_embedder("hash", p.model_dump())
