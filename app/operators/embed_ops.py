"""임베딩 연산자 (slot="embed"). fn(p, ctx) → Embedder (embed_passages / embed_query / name / dim)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.config import EmbedConfig
from app.core.embedding.embedders import get_embedder
from app.operators import operator


class _Common(BaseModel):
    batch_size: int = Field(32, ge=1, le=1024, title="배치 크기")
    normalize: bool = Field(True, title="벡터 정규화")


class STParams(_Common):
    model: str = Field("intfloat/multilingual-e5-small", title="모델", description="Hugging Face 모델 이름")
    query_prefix: str = Field("query: ", title="질문 접두어", description="e5 계열은 'query: '.")
    passage_prefix: str = Field("passage: ", title="문서 접두어", description="e5 계열은 'passage: '.")


class OpenAIParams(_Common):
    model: str = Field("text-embedding-3-small", title="모델")
    dim: int | None = Field(None, ge=1, le=8192, title="차원", description="OpenAI dimensions. 비우면 모델 기본값.")


class HashParams(BaseModel):
    model: str = Field("hash", title="이름 (기록용)")
    dim: int | None = Field(None, ge=1, le=8192, title="차원", description="비우면 256.")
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
