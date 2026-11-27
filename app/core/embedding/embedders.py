"""Embedding 제공자 (교체 가능).

공통 인터페이스
    embed_passages(texts) -> np.ndarray [n, dim]
    embed_query(text)     -> np.ndarray [dim]

구현
- HashEmbedder               : 문자 n-gram 해싱. 외부 모델 없이 동작 (테스트/교육용, '의미' 이해 없음).
- SentenceTransformerEmbedder: 로컬 사전학습 모델 (예: intfloat/multilingual-e5-small, BAAI/bge-m3).
- OpenAIEmbedder             : OpenAI Embeddings API (/v1/embeddings) 직접 호출.

e5 계열은 학습 시 "query: " / "passage: " 접두어를 사용했으므로 동일하게 붙여야 성능이 나온다.
normalize=True 이면 L2 정규화 → 내적 = 코사인 유사도.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
from typing import Protocol

import numpy as np

from app.cancellation import checkpoint
from app.workers.execution import encoder_operation
from app.core.http import ProviderAuthenticationError, post_with_retry
from app.observability.provider_usage import record_embedding

OPENAI_EMBEDDING_DIMENSIONS = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
}
OPENAI_FIXED_EMBEDDING_MODEL = "text-embedding-ada-002"  # dimensions 파라미터를 받지 않는 모델
OPENAI_EMBEDDING_BATCH_MAX = 2048
# 한 요청에 넣을 입력의 UTF-8 바이트 상한. 토크나이저 없이 토큰 수(≤ 바이트 수)를 넉넉히 묶는다.
OPENAI_EMBEDDING_REQUEST_BYTES = 300_000
HASH_EMBEDDING_DIM_MAX = 8192
HASH_EMBEDDING_DIM_DEFAULT = 256


class Embedder(Protocol):
    name: str
    dim: int | None  # OpenAI 는 차원을 비우면 첫 응답 뒤에 알게 된다

    def embed_passages(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


def l2_normalize(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.clip(n, 1e-12, None)


class HashEmbedder:
    """문자 2~3-gram 을 해시해 고정 차원 벡터에 더한다 (feature hashing).
    키워드가 겹치면 유사도가 올라가지만, 동의어/의미는 이해하지 못한다 → Dense 모델과 비교 학습용."""

    def __init__(self, dim: int | None = None, normalize: bool = True):
        self.dim = dim or HASH_EMBEDDING_DIM_DEFAULT
        self.normalize = normalize
        self.name = f"hash-{self.dim}"

    def _vec(self, text: str) -> np.ndarray:
        checkpoint()
        v = np.zeros(self.dim, dtype=np.float32)
        t = " ".join(text.lower().split())
        for n in (2, 3):
            for i in range(len(t) - n + 1):
                h = int.from_bytes(hashlib.md5(t[i:i + n].encode()).digest()[:4], "little")
                v[h % self.dim] += 1.0 if (h >> 31) & 1 else -1.0
        return v

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        m = np.stack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), np.float32)
        return l2_normalize(m) if self.normalize else m

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_passages([text])[0]


class SentenceTransformerEmbedder:
    def __init__(self, model: str, *, query_prefix: str = "", passage_prefix: str = "", batch_size: int = 32,
                 normalize: bool = True):
        self.model = _load_st(model)
        self.dim = int(self.model.get_sentence_embedding_dimension())
        self.name = model
        self.query_prefix, self.passage_prefix = query_prefix, passage_prefix
        self.batch_size, self.normalize = batch_size, normalize

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        parts = []
        for start in range(0, len(texts), self.batch_size):
            with encoder_operation('sentence_transformer.encode'):
                parts.append(self.model.encode([self.passage_prefix + t for t in texts[start:start + self.batch_size]],
                    batch_size=self.batch_size, normalize_embeddings=self.normalize, convert_to_numpy=True,
                    show_progress_bar=False).astype(np.float32))
        return np.concatenate(parts) if parts else np.zeros((0, self.dim), np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        with encoder_operation('sentence_transformer.encode_query'):
            return self.model.encode([self.query_prefix + text], normalize_embeddings=self.normalize,
                                     convert_to_numpy=True, show_progress_bar=False)[0].astype(np.float32)


@lru_cache(maxsize=4)
def _load_st(model_name: str):
    with encoder_operation('sentence_transformer.load'):
        from sentence_transformers import SentenceTransformer
        return SentenceTransformer(model_name, device=None)


class OpenAIEmbedder:
    """POST {base_url}/embeddings  body={"model", "input": [..], "dimensions"?}

    dim 을 비우면 첫 응답에서 차원을 알게 된다. 그 전에 dim 을 물으면 None 이다."""

    def __init__(self, model: str, *, api_key: str | None, base_url: str, dim: int | None = None,
                 batch_size: int = 32, normalize: bool = True):
        if not api_key:
            raise RuntimeError("OpenAI API 키가 없습니다. 접속 설정에서 키를 넣거나 서버의 OPENAI_API_KEY 를 설정하세요.")
        self._url = base_url.rstrip("/") + "/embeddings"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self.name = model
        self.dim = dim
        self._requested_dim = dim if model != OPENAI_FIXED_EMBEDDING_MODEL else None
        self.batch_size, self.normalize = batch_size, normalize
        self.usage_tokens = 0

    def _call(self, texts: list[str]) -> np.ndarray:
        body: dict = {"model": self.name, "input": texts}
        if self._requested_dim:
            body["dimensions"] = self._requested_dim
        response = post_with_retry(self._url, json=body, headers=self._headers, timeout=60, attempts=5)
        if response.status_code == 401:
            raise ProviderAuthenticationError("OpenAI API error 401: API 키 인증을 확인하세요.")
        if response.status_code == 403:
            raise RuntimeError("OpenAI API error 403: 인증 또는 접근 권한을 확인하세요.")
        response.raise_for_status()
        data = response.json()
        record_embedding(self.name, data.get("model"))
        self.usage_tokens += data.get("usage", {}).get("total_tokens", 0)
        m = np.array([d["embedding"] for d in sorted(data["data"], key=lambda d: d["index"])], dtype=np.float32)
        self.dim = m.shape[1]
        return l2_normalize(m) if self.normalize else m

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        parts = []
        batch: list[str] = []
        size = 0
        for text in texts:
            length = len(text.encode("utf-8"))
            if batch and (len(batch) >= self.batch_size or size + length > OPENAI_EMBEDDING_REQUEST_BYTES):
                parts.append(self._call(batch))
                batch, size = [], 0
            batch.append(text)
            size += length
        if batch:
            parts.append(self._call(batch))
        return np.concatenate(parts) if parts else np.zeros((0, self.dim or 0), np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._call([text])[0]
