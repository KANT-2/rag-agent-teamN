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
import time
from functools import lru_cache
from typing import Protocol

import httpx
import numpy as np

from app.cancellation import checkpoint
from app.config import (
    OPENAI_API_BASE_URL, OPENAI_EMBEDDING_REQUEST_TOKENS, OPENAI_FIXED_EMBEDDING_MODEL, EmbedConfig, get_settings,
)


class Embedder(Protocol):
    name: str
    dim: int

    def embed_passages(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


def l2_normalize(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.clip(n, 1e-12, None)


class HashEmbedder:
    """문자 2~3-gram 을 해시해 고정 차원 벡터에 더한다 (feature hashing).
    키워드가 겹치면 유사도가 올라가지만, 동의어/의미는 이해하지 못한다 → Dense 모델과 비교 학습용."""

    def __init__(self, cfg: EmbedConfig):
        self.cfg = cfg
        self.dim = cfg.dim or 256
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
        return l2_normalize(m) if self.cfg.normalize else m

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_passages([text])[0]


class SentenceTransformerEmbedder:
    def __init__(self, cfg: EmbedConfig):
        from sentence_transformers import SentenceTransformer  # 무거운 import 는 사용 시점에

        self.cfg = cfg
        self.model = _load_st(cfg.model)
        self.dim = int(self.model.get_sentence_embedding_dimension())
        self.name = cfg.model

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return self.model.encode([self.cfg.passage_prefix + t for t in texts], batch_size=self.cfg.batch_size,
                                 normalize_embeddings=self.cfg.normalize, convert_to_numpy=True,
                                 show_progress_bar=False).astype(np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self.model.encode([self.cfg.query_prefix + text], normalize_embeddings=self.cfg.normalize,
                                 convert_to_numpy=True, show_progress_bar=False)[0].astype(np.float32)


@lru_cache(maxsize=4)
def _load_st(model_name: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name, device=None)


class OpenAIEmbedder:
    """POST {base_url}/embeddings  body={"model", "input": [..], "dimensions"?}"""

    def __init__(self, cfg: EmbedConfig, *, openai_api_key: str | None = None):
        s = get_settings()
        api_key = openai_api_key or s.openai_api_key
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY 가 설정되지 않았습니다 (.env)")
        self.cfg = cfg
        self.name = cfg.model
        base_url = OPENAI_API_BASE_URL if openai_api_key else s.openai_base_url
        self._url = base_url.rstrip("/") + "/embeddings"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._dim = cfg.dim
        self.usage_tokens = 0

    @property
    def dim(self) -> int:
        if self._dim is None:
            return self._call(["dim probe"]).shape[1]
        return self._dim

    def _call(self, texts: list[str]) -> np.ndarray:
        body: dict = {"model": self.cfg.model, "input": texts}
        if self.cfg.dim and self.cfg.model != OPENAI_FIXED_EMBEDDING_MODEL:
            body["dimensions"] = self.cfg.dim
        for attempt in range(5):
            checkpoint()
            r = httpx.post(self._url, json=body, headers=self._headers, timeout=60)
            checkpoint()
            if r.status_code in (429, 500, 502, 503) and attempt < 4:
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            break
        data = r.json()
        self.usage_tokens += data.get("usage", {}).get("total_tokens", 0)
        m = np.array([d["embedding"] for d in sorted(data["data"], key=lambda d: d["index"])], dtype=np.float32)
        self._dim = m.shape[1]
        return l2_normalize(m) if self.cfg.normalize else m

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        parts = []
        batch = []
        size = 0
        for text in texts:
            # UTF-8 length bounds the token count without downloading a tokenizer.
            length = len(text.encode("utf-8"))
            if batch and (len(batch) >= self.cfg.batch_size or size + length > OPENAI_EMBEDDING_REQUEST_TOKENS):
                parts.append(self._call(batch))
                batch, size = [], 0
            batch.append(text)
            size += length
        if batch:
            parts.append(self._call(batch))
        return np.concatenate(parts) if parts else np.zeros((0, self.dim), np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._call([text])[0]


_CACHE: dict[str, Embedder] = {}


def get_embedder(cfg: EmbedConfig, *, openai_api_key: str | None = None) -> Embedder:
    if cfg.provider == "openai":
        return OpenAIEmbedder(cfg, openai_api_key=openai_api_key)
    key = cfg.model_dump_json()
    if key not in _CACHE:
        cls = {"hash": HashEmbedder, "sentence_transformers": SentenceTransformerEmbedder}[cfg.provider]
        _CACHE[key] = cls(cfg)
    return _CACHE[key]


def cosine_similarity_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """교육용: cos(a,b) = a·b / (|a||b|). Qdrant 결과와 비교할 때 사용."""
    return l2_normalize(a) @ l2_normalize(b).T
