import json

from rag_agent.config import ABSTAIN_ANSWER
from rag_agent.response import finalize_response


def test_garbage_becomes_valid_abstain():
    for raw in (None, "문자열", [], {}, {"answer": "   "}):
        out = finalize_response(raw)
        assert out["answer"] == ABSTAIN_ANSWER
        assert out["evidence"] == []
        assert out["abstained"] is True
        assert out["retrieved_chunk_ids"] == []


def test_pdf_page_must_be_int_or_null():
    raw = {
        "answer": "답",
        "evidence": [
            {"document_id": "MAN-LASER-CVL2508", "pdf_page": True},  # bool 은 정수로 치지 않음
            {"document_id": "MAN-LASER-CVL2508", "pdf_page": "12"},  # 숫자 문자열은 정수로
            {"document_id": "MAN-LASER-CVL2508", "pdf_page": 9999},  # 쪽수 범위 밖
            {"document_id": "MAN-INKJET-CVT830", "pdf_page": 0},
        ],
    }
    pages = [(e["document_id"], e["pdf_page"]) for e in finalize_response(raw)["evidence"]]
    # 같은 문서·같은 쪽(None)은 한 번만 남는다
    assert pages == [("MAN-LASER-CVL2508", None), ("MAN-LASER-CVL2508", 12), ("MAN-INKJET-CVT830", None)]


def test_unknown_document_dropped_and_limits():
    raw = {
        "answer": "답",
        "evidence": [{"document_id": "OTHER", "pdf_page": 1}]
        + [{"document_id": "MAN-LASER-CVL2508", "pdf_page": p} for p in range(1, 10)],
        "retrieved_chunk_ids": [f"c{i}" for i in range(30)] + [123],
    }
    out = finalize_response(raw)
    assert [e["pdf_page"] for e in out["evidence"]] == [1, 2, 3, 4, 5]
    assert len(out["retrieved_chunk_ids"]) == 20


def test_usage_always_present_with_models():
    out = finalize_response(None)
    assert out["usage"]["model"] == "gpt-6-luna"
    assert out["usage"]["embedding_model"] == "text-embedding-3-small"
    assert out["usage"]["total_tokens"] == 0

    out = finalize_response({"answer": "답", "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": True}})
    assert out["usage"]["total_tokens"] == 120


def test_usage_matches_spec_fields():
    # 규격 #621 6·13·14절 + 11/24 Day-2 공지: model, input/output/total, embedding_model, cache_hit(불리언)
    out = finalize_response({"answer": "답", "usage": {"input_tokens": 100, "output_tokens": 20,
                                                      "embedding_input_tokens": 7}})["usage"]
    assert list(out) == ["model", "input_tokens", "output_tokens", "total_tokens", "embedding_model", "cache_hit"]
    assert out["cache_hit"] is False
    assert "embedding_input_tokens" not in out  # 임베딩 토큰은 넣지 않는다 (14절)


def test_cache_hit_only_true_boolean_with_zero_tokens():
    hit = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    assert finalize_response({"answer": "답", "usage": {**hit, "cache_hit": True}})["usage"]["cache_hit"] is True
    assert finalize_response({"answer": "답", "usage": {**hit, "cache_hit": "true"}})["usage"]["cache_hit"] is False
    assert finalize_response({"answer": "답", "usage": {**hit, "cache_hit": None}})["usage"]["cache_hit"] is False
    # LLM 을 불렀는데(토큰 > 0) cache_hit=true 라고 하면 false 로 고친다
    called = {"input_tokens": 50, "output_tokens": 5, "total_tokens": 55, "cache_hit": True}
    assert finalize_response({"answer": "답", "usage": called})["usage"]["cache_hit"] is False


def test_agent_reports_cache_hit(monkeypatch):
    from rag_agent import agent

    stored = {"answer": "저장된 답", "evidence": [], "abstained": False, "retrieved_chunk_ids": [],
              "usage": {"input_tokens": 900, "output_tokens": 30, "total_tokens": 930}}
    monkeypatch.setattr(agent, "CACHE_MODE", True)
    monkeypatch.setattr(agent.cache, "get", lambda question: stored)
    usage = finalize_response(agent.answer_question("아무 질문"))["usage"]
    assert usage["cache_hit"] is True
    assert (usage["input_tokens"], usage["output_tokens"], usage["total_tokens"]) == (0, 0, 0)
    assert usage["model"] == "gpt-6-luna" and usage["embedding_model"] == "text-embedding-3-small"


def test_size_under_64kb():
    out = finalize_response({"answer": "가" * 100_000, "evidence": []})
    assert len(json.dumps(out, ensure_ascii=False).encode("utf-8")) < 64 * 1024
