"""OpenAI 호출 모음. 모든 호출의 토큰 사용량을 돌려줘서 로그·usage 에 남길 수 있게 한다.

키는 .env 의 OPENAI_API_KEY 에서 읽고, 어디에도 출력하지 않는다.
"""

import json
import os
import time
from functools import lru_cache

import numpy as np
from openai import OpenAI

from .config import EMBEDDING_MODEL, GENERATION_MODEL, LLM_TIMEOUT_SEC


@lru_cache(maxsize=1)
def client() -> OpenAI:
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY 가 .env 에 없습니다")
    # 재시도 1번까지만 (60초 제한 안에서 끝나야 함)
    return OpenAI(timeout=LLM_TIMEOUT_SEC, max_retries=1)


def embed_texts(texts: list[str], model: str = EMBEDDING_MODEL) -> tuple[np.ndarray, int]:
    resp = client().embeddings.create(model=model, input=texts)
    vecs = np.array([d.embedding for d in resp.data], dtype=np.float32)
    return vecs, int(resp.usage.total_tokens)


def embed_query(text: str, model: str = EMBEDDING_MODEL) -> tuple[np.ndarray, dict]:
    t0 = time.perf_counter()
    vecs, tokens = embed_texts([text], model)
    v = vecs[0] / np.linalg.norm(vecs[0])
    return v, {"model": model, "input_tokens": tokens, "ms": round((time.perf_counter() - t0) * 1000)}


def chat_json(
    messages: list[dict],
    schema: dict,
    model: str = GENERATION_MODEL,
    reasoning_effort: str | None = "low",
    max_output_tokens: int = 2000,
) -> tuple[dict, dict]:
    """JSON 스키마로 답을 받는다. (파싱된 결과, 사용량) 을 돌려준다."""
    kwargs = {
        "model": model,
        "messages": messages,
        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}},
        "max_completion_tokens": max_output_tokens,
    }
    if reasoning_effort:
        kwargs["reasoning_effort"] = reasoning_effort
    t0 = time.perf_counter()
    resp = client().chat.completions.create(**kwargs)
    u = resp.usage
    details = getattr(u, "completion_tokens_details", None)
    usage = {
        "model": resp.model,
        "input_tokens": int(u.prompt_tokens),
        "output_tokens": int(u.completion_tokens),
        "reasoning_tokens": int(getattr(details, "reasoning_tokens", 0) or 0),
        "ms": round((time.perf_counter() - t0) * 1000),
        "finish_reason": resp.choices[0].finish_reason,
    }
    content = resp.choices[0].message.content or "{}"
    return json.loads(content), usage
