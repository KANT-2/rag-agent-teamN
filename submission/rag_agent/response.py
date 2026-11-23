"""Runner 응답 형식(공지 621 5번)을 지키게 만드는 마지막 안전망.

형식이 하나라도 틀리면 그 문항은 0점이다. agent 가 어떤 값을 돌려주든
여기를 거치면 answer 는 비어 있지 않고, evidence 는 배열이고,
pdf_page 는 정수 또는 null 이고, 전체 크기는 64KB 아래가 된다.
"""

import json
from typing import Any

from .config import (
    ABSTAIN_ANSWER,
    DOCUMENT_IDS,
    EMBEDDING_MODEL,
    GENERATION_MODEL,
    MAX_ANSWER_CHARS,
    MAX_EVIDENCE,
    MAX_RESPONSE_BYTES,
    MAX_RETRIEVED_IDS,
    PAGE_COUNTS,
)


def _clean_page(value: Any, doc_id: str) -> int | None:
    # JSON 의 true/false 는 파이썬에서 int 로도 통하므로 먼저 걸러 낸다.
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int):
        return None
    if value < 1 or value > PAGE_COUNTS[doc_id]:
        return None
    return value


def _clean_str(value: Any, limit: int = 200) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()[:limit]
    return None


_USAGE_INT_KEYS = ("input_tokens", "output_tokens", "total_tokens")


def _clean_usage(value: Any) -> dict:
    """규격 v2 의 usage (11/24 09:00부터 필수). 모델 이름과 토큰 수만 넣고 비밀 값은 절대 넣지 않는다.

    - 임베딩 토큰은 넣지 않는다 (규격 14절: embedding_model 에 모델 ID만).
    - cache_hit 는 항상 true/false (13절, 11/24 Day-2 공지). true 는 캐시로 답해 토큰이 0일 때만.
    """
    value = value if isinstance(value, dict) else {}
    usage: dict = {"model": value.get("model") if isinstance(value.get("model"), str) else GENERATION_MODEL}
    for key in _USAGE_INT_KEYS:
        v = value.get(key)
        usage[key] = v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    usage["total_tokens"] = max(usage["total_tokens"], usage["input_tokens"] + usage["output_tokens"])
    usage["embedding_model"] = (
        value.get("embedding_model") if isinstance(value.get("embedding_model"), str) else EMBEDDING_MODEL
    )
    # LLM 을 실제로 불렀다면(토큰 > 0) 캐시 적중으로 보고하지 않는다 ("API 호출했는데 토큰 0" 금지의 반대쪽 안전장치)
    usage["cache_hit"] = value.get("cache_hit") is True and usage["total_tokens"] == 0
    return usage


def _size(payload: dict) -> int:
    return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def finalize_response(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}

    answer = raw.get("answer")
    abstained = raw.get("abstained") is True
    if not isinstance(answer, str) or not answer.strip():
        answer, abstained = ABSTAIN_ANSWER, True
    answer = answer.strip()[:MAX_ANSWER_CHARS]

    evidence: list[dict] = []
    raw_evidence = raw.get("evidence")
    for item in raw_evidence if isinstance(raw_evidence, list) else []:
        if not isinstance(item, dict) or item.get("document_id") not in DOCUMENT_IDS:
            continue
        doc_id = item["document_id"]
        entry = {
            "document_id": doc_id,
            "pdf_page": _clean_page(item.get("pdf_page"), doc_id),
            "title": _clean_str(item.get("title")),
            "section": _clean_str(item.get("section")),
            "url": _clean_str(item.get("url"), limit=500),
        }
        if any(e["document_id"] == doc_id and e["pdf_page"] == entry["pdf_page"] for e in evidence):
            continue  # 같은 문서·같은 쪽은 한 번만
        evidence.append(entry)
        if len(evidence) == MAX_EVIDENCE:
            break

    raw_ids = raw.get("retrieved_chunk_ids")
    retrieved = [c[:200] for c in (raw_ids if isinstance(raw_ids, list) else []) if isinstance(c, str)]
    retrieved = retrieved[:MAX_RETRIEVED_IDS]

    payload = {
        "answer": answer,
        "evidence": evidence,
        "abstained": abstained,
        "retrieved_chunk_ids": retrieved,
        "usage": _clean_usage(raw.get("usage")),
    }
    # 위 제한만으로도 64KB 를 넘을 일은 없지만, 혹시 넘으면 답변을 줄인다.
    while _size(payload) > MAX_RESPONSE_BYTES - 1024 and len(payload["answer"]) > 100:
        payload["answer"] = payload["answer"][: len(payload["answer"]) // 2]
    return payload
