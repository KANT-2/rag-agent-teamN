"""임베딩 연산자 (slot="embed"). fn(p, ctx) → Embedder (embed_passages / embed_query / name / dim)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import (
    HASH_EMBEDDING_DIM_MAX, OPENAI_EMBEDDING_BATCH_MAX, OPENAI_EMBEDDING_DIMENSIONS,
    OPENAI_FIXED_EMBEDDING_MODEL, EmbedConfig, validate_openai_embedding,
)
from app.core.embedding.embedders import get_embedder
from app.operators import operator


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


def embed_config(op: str, params: dict[str, Any]) -> EmbedConfig | None:
    """기본 임베딩이면 EmbedConfig 로 (캐시 키를 예전과 같게)."""
    if op not in ("sentence_transformers", "openai", "hash"):
        return None
    return EmbedConfig(provider=op, **params)


def embed_key(op: str, params: dict[str, Any]) -> dict[str, Any]:
    """임베딩 캐시 키 재료. batch_size 는 결과를 바꾸지 않으므로 뺀다."""
    cfg = embed_config(op, params)
    if cfg is not None:
        return cfg.model_dump(exclude={"batch_size"})
    return {"op": op, "params": {k: v for k, v in params.items() if k != "batch_size"}}


@operator("embed", "sentence_transformers", "로컬 모델 (sentence-transformers)", STParams,
          "CPU/GPU 에서 돌리는 로컬 임베딩 모델.")
def st(p: STParams, ctx: Any = None):
    return get_embedder(EmbedConfig(provider="sentence_transformers", **p.model_dump()))


@operator("embed", "openai", "OpenAI API", OpenAIParams, "OpenAI Embeddings API. 키가 필요합니다.")
def openai(p: OpenAIParams, ctx: Any = None):
    return get_embedder(EmbedConfig(provider="openai", **p.model_dump()),
                        openai_api_key=getattr(ctx, "openai_api_key", None))


@operator("embed", "hash", "해시 · 테스트용, 의미 없음", HashParams, "글자 n-gram 해시. 의미는 모르고 키워드 겹침만 봅니다.")
def hash_(p: HashParams, ctx: Any = None):
    return get_embedder(EmbedConfig(provider="hash", **p.model_dump()))
