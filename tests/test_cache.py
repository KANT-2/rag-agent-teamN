"""단계별 캐시: 적중/미적중, 끄기(bypass)·읽기 전용·쓰기 전용, 오프라인 재사용, 해시 분리, Trace·실험 기록."""
from __future__ import annotations

import json

import numpy as np
import pytest
from conftest import set_method

from app.config import PipelineConfig, index_version_id, stable_hash
from app.observability.tracer import load_trace
from app.storage import db
from app.storage.artifacts import read_array


class Counter:
    """실제 모듈을 감싸 몇 번 불렸는지 센다 (결과는 그대로)."""

    def __init__(self, fn):
        self.fn, self.calls = fn, 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return self.fn(*args, **kwargs)


@pytest.fixture()
def counted(monkeypatch):
    """질문 임베딩·LLM 생성·벡터 검색 호출 횟수."""
    from app.operators import answer_ops, embed_ops
    from app.pipeline import online

    calls = {"embed_query": 0, "generate": 0, "vector_search": 0}
    real_get_embedder = embed_ops.get_embedder
    real_get_provider = answer_ops.get_provider
    real_search = online.vector_store.search

    wrapped: set[int] = set()

    def count(obj, method, name):
        # 임베더·공급자 객체는 재사용되므로, 이 테스트 동안만 한 번 감싼다 (끝나면 monkeypatch 가 되돌림)
        if id(obj) in wrapped:
            return obj
        wrapped.add(id(obj))
        orig = getattr(obj, method)

        def wrapper(*a, **k):
            calls[name] += 1
            return orig(*a, **k)
        monkeypatch.setattr(obj, method, wrapper)
        return obj

    def get_embedder(op, params, **kw):
        return count(real_get_embedder(op, params, **kw), "embed_query", "embed_query")

    def get_provider(name, **kw):
        return count(real_get_provider(name, **kw), "generate", "generate")

    def search(*a, **k):
        calls["vector_search"] += 1
        return real_search(*a, **k)

    monkeypatch.setattr(embed_ops, "get_embedder", get_embedder)
    monkeypatch.setattr(answer_ops, "get_provider", get_provider)
    monkeypatch.setattr(online.vector_store, "search", search)
    return calls


@pytest.fixture()
def index(lab_env, test_cfg):
    from app.pipeline.offline import build_index

    return build_index(test_cfg).index_version


def _hits(out):
    return {name: c["hit"] for name, c in out["cache"].items()}


def test_cache_settings_do_not_change_pipeline_identity(test_cfg):
    base_hash = test_cfg.config_hash()
    base_iv = index_version_id(test_cfg, "ds")
    assert base_hash == stable_hash(test_cfg.model_dump(exclude={"name", "cache"}))
    test_cfg.cache.enabled = False
    test_cfg.cache.llm_generation = "write"
    test_cfg.cache.index = "bypass"
    assert test_cfg.config_hash() == base_hash and index_version_id(test_cfg, "ds") == base_iv
    again = PipelineConfig.from_yaml_str(test_cfg.to_yaml())
    assert again.cache.enabled is False and again.config_hash() == base_hash


def test_second_identical_query_hits_every_online_stage(index, test_cfg, counted):
    from app.pipeline.online import run_query

    first = run_query("MFC-B200DW 용지 걸림 해결 방법", test_cfg, index, "t")
    second = run_query("MFC-B200DW 용지 걸림 해결 방법", test_cfg, index, "t")
    assert set(_hits(first).values()) == {False}
    assert _hits(second) == {"dense_retrieval": True, "llm_generation": True}  # 검색이 캐시면 질문 임베딩도 건너뜀
    assert counted == {"embed_query": 1, "generate": 1, "vector_search": 1}  # 두 번째는 다시 계산하지 않았다
    assert [r["chunk_id"] for r in second["retrieval"]] == [r["chunk_id"] for r in first["retrieval"]]
    assert second["generation"]["answer"] == first["generation"]["answer"] and second["generation"]["cached"]
    # Trace 에 적중 여부·키·아낀 시간이 남는다
    stages = {s["stage_name"]: s for s in load_trace(second["trace_id"])}
    assert stages["llm_generation"]["cache_hit"] == 1 and stages["llm_generation"]["cache_key"]
    assert stages["dense_retrieval"]["cache_saved_ms"] is not None
    assert stages["context_assembly"]["cache_hit"] is None  # 캐시 대상이 아닌 단계


def test_disabled_cache_reexecutes_modules_and_stores_nothing(index, test_cfg, counted):
    from app.pipeline.online import run_query

    test_cfg.cache.enabled = False
    before = db.get_conn().execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0]
    for _ in range(2):
        out = run_query("MFC-B200DW 용지 걸림 해결 방법", test_cfg, index, "t")
        assert set(_hits(out).values()) == {None}
    assert counted == {"embed_query": 2, "generate": 2, "vector_search": 2}
    assert db.get_conn().execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0] == before
    stages = load_trace(out["trace_id"])
    assert all(s["cache_hit"] is None for s in stages)


def test_single_stage_bypass_and_read_write_only_modes(index, test_cfg, counted):
    from app.pipeline.online import run_query

    q = "TS-05 오류 코드"
    run_query(q, test_cfg, index, "t")
    test_cfg.cache.llm_generation = "bypass"
    out = run_query(q, test_cfg, index, "t")
    assert _hits(out)["dense_retrieval"] is True and _hits(out)["llm_generation"] is None
    assert counted["generate"] == 2 and counted["vector_search"] == 1

    # read: 없으면 계산하지만 저장하지 않는다
    test_cfg.cache.retrieval = "read"
    other = "토너 교체"
    run_query(other, test_cfg, index, "t")
    run_query(other, test_cfg, index, "t")
    assert counted["vector_search"] == 3  # 두 질문 모두 저장되지 않아 매번 검색
    # write: 있어도 다시 계산해 덮어쓴다
    test_cfg.cache.retrieval = "write"
    out = run_query(q, test_cfg, index, "t")
    assert _hits(out)["dense_retrieval"] is False and counted["vector_search"] == 4


def test_hybrid_and_rerank_stages_are_cached(index, test_cfg, monkeypatch):
    from app.pipeline import online
    from app.schemas.models import RerankResult

    calls = {"rerank": 0}

    def fake_rerank(query, candidates, model):
        calls["rerank"] += 1
        return [RerankResult(chunk_id=c, original_rank=i, rerank_score=1.0 / i, new_rank=i, rank_change=0)
                for i, (c, _) in enumerate(candidates, start=1)]

    monkeypatch.setattr("app.core.reranking.cross_encoder.rerank", fake_rerank)
    test_cfg = set_method(test_cfg, "hybrid", rerank=True)
    online.run_query("무선 LAN 설정", test_cfg, index, "t", generate=False)
    out = online.run_query("무선 LAN 설정", test_cfg, index, "t", generate=False)
    # 검색 결과가 캐시에서 나오면 질문 임베딩은 계산하지도 않는다 (단계 자체가 없음)
    assert {k: v for k, v in _hits(out).items()} == {
        "dense_retrieval": True, "bm25_retrieval": True, "rrf_fusion": True, "reranking": True}
    assert calls["rerank"] == 1


def test_offline_parse_and_embedding_reuse_and_index_rebuild_policy(lab_env, test_cfg, monkeypatch):
    from app.operators import embed_ops, parse_ops
    from app.pipeline import offline

    parse_calls = Counter(parse_ops.parse_pdf)
    monkeypatch.setattr(parse_ops, "parse_pdf", parse_calls)
    first = offline.build_index(test_cfg)
    vectors_first = read_array(f"indexes/{first.index_version}/vectors.npy")
    assert parse_calls.calls == 1

    # 같은 인덱스: 기본 정책은 그대로 재사용(아무것도 다시 하지 않음)
    assert offline.build_index(test_cfg).index_version == first.index_version and parse_calls.calls == 1

    # index=bypass: 다시 빌드하되 파싱·임베딩은 캐시에서 → 모델 호출 없음, 결과는 같다
    embed_calls = Counter(lambda *a, **k: pytest.fail("임베딩 모델을 다시 부르면 안 됩니다"))
    test_cfg.cache.index = "bypass"
    monkeypatch.setattr(embed_ops, "get_embedder", embed_calls)
    rebuilt = offline.build_index(test_cfg)
    assert rebuilt.index_version != first.index_version and parse_calls.calls == 1 and embed_calls.calls == 0
    assert offline.latest_index_version(first.index_version) == rebuilt.index_version
    assert np.array_equal(read_array(f"indexes/{rebuilt.index_version}/vectors.npy"), vectors_first)
    assert np.array_equal(read_array(f"indexes/{first.index_version}/vectors.npy"), vectors_first)
    stages = {s["stage_name"]: s for s in load_trace(rebuilt.trace_id)}
    assert stages["pdf_parsing"]["cache_hit"] == 1 and stages["embedding"]["cache_hit"] == 1

    # 캐시를 끄면 실제로 다시 파싱·임베딩한다
    monkeypatch.undo()
    parse_calls = Counter(parse_ops.parse_pdf)
    monkeypatch.setattr(parse_ops, "parse_pdf", parse_calls)
    test_cfg.cache.enabled = False
    again = offline.build_index(test_cfg)
    assert parse_calls.calls == 1 and again.index_version not in {first.index_version, rebuilt.index_version}
    stages = {s["stage_name"]: s for s in load_trace(again.trace_id)}
    assert stages["pdf_parsing"]["cache_hit"] is None and stages["embedding"]["cache_hit"] is None


def test_openai_generation_cache_distinguishes_execution_credentials(index, test_cfg, monkeypatch):
    from types import SimpleNamespace

    from app.config import Step
    from app.core.generation.providers import LLMResponse
    from app.operators import answer_ops
    from app.pipeline.online import run_query

    test_cfg.generation = Step(op="openai", params={"model": "fixture-model"})
    calls = []

    def provider(name, *, api_key, base_url):
        calls.append(api_key)
        answer = "개인" if api_key else "서버"
        return SimpleNamespace(generate=lambda *args: LLMResponse(answer, 1, 1, 1, {}))

    monkeypatch.setattr(answer_ops, "get_provider", provider)
    keys = [None, "test-personal-key", "test-personal-key"]
    answers = [run_query("토너 교체", test_cfg, index, openai_api_key=key)["generation"] for key in keys]
    assert [reply["answer"] for reply in answers] == ["서버", "개인", "개인"]
    assert [reply["cached"] for reply in answers] == [False, False, True]
    assert calls == keys[:2]


def test_empty_generated_answer_is_not_reused_from_cache(index, test_cfg):
    from app.pipeline.online import run_query
    from app.storage import cache

    first = run_query("토너 교체", test_cfg, index)
    key = first["cache"]["llm_generation"]["key"]
    previous = cache.get("llm_generation", key).value
    cache.put("llm_generation", key, {**previous, "v": {**previous["v"], "text": ""}})

    recovered = run_query("토너 교체", test_cfg, index)
    assert recovered["generation"]["answer"] == first["generation"]["answer"]
    assert recovered["generation"]["cached"] is False
    assert run_query("토너 교체", test_cfg, index)["generation"]["cached"] is True


def test_chunking_change_reuses_parse_cache_and_matching_texts(lab_env, test_cfg):
    from app.pipeline import offline

    offline.build_index(test_cfg)
    rep = test_cfg.indexes[0].represent.params
    rep["section_path"] = not rep["section_path"]
    other = offline.build_index(test_cfg)
    stages = {s["stage_name"]: s for s in load_trace(other.trace_id)}
    assert stages["pdf_parsing"]["cache_hit"] == 1          # 파싱 설정은 같다
    emb = json.loads(db.query("SELECT output_reference FROM stage_traces WHERE stage_id=?",
                              (stages["embedding"]["stage_id"],))[0]["output_reference"])
    assert emb.get("summary", emb)["cache_misses"] > 0      # 섹션 경로를 붙인 텍스트는 새로 임베딩


def test_cache_api_lists_and_clears(index, test_cfg):
    from app.api.routes import pipeline as web
    from app.pipeline.online import run_query

    run_query("토너 교체", test_cfg, index, "t")
    run_query("토너 교체", test_cfg, index, "t")
    stats = {s["stage"]: s for s in web.cache_stats()["stages"]}
    assert stats["llm_generation"]["entries"] == 1 and stats["llm_generation"]["hits"] == 1
    assert stats["embedding"]["entries"] > 0 and stats["pdf_parsing"]["entries"] == 1
    assert web.cache_clear("llm_generation")["deleted"] == 1
    assert {s["stage"]: s for s in web.cache_stats()["stages"]}["llm_generation"]["entries"] == 0
    assert web.cache_clear(None)["deleted"] > 0 and web.cache_stats()["total"]["entries"] == 0


def test_experiment_summary_reports_cache_hit_rates(lab_env, test_cfg):
    from app.experiments.runner import create_experiment, run_experiment

    cases = [{"question_id": f"s{i}", "question": "MFC-B200DW 용지 걸림", "gold_source_file": "sample_manual.pdf",
              "gold_pdf_pages": [2], "origin": "smoke"} for i in (1, 2)]
    (lab_env / "data" / "eval" / "smoke.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases),
                                                            encoding="utf-8")
    summary = run_experiment(create_experiment("cache", "t", test_cfg, "smoke"))
    # 같은 질문 두 번: 두 번째 질문은 모든 단계가 캐시 적중
    assert summary["cache_enabled"] is True
    assert summary["cache"]["llm_generation"] == {**summary["cache"]["llm_generation"], "lookups": 2, "hits": 1, "hit_rate": 0.5}
    test_cfg.cache.enabled = False
    off = run_experiment(create_experiment("nocache", "t", test_cfg, "smoke"))
    assert off["cache"] == {} and off["cache_enabled"] is False


def _resolve(ref):
    """Trace 입력·출력 참조 → 실제 내용 (크면 산출물 파일에 있다)."""
    from app.storage.artifacts import read_json

    if not ref:
        return None
    if "artifact" in ref:
        return read_json(ref["artifact"])
    return ref.get("inline", ref)


def test_trace_records_readable_content_not_just_ids(index, test_cfg):
    from app.pipeline.online import run_query

    test_cfg = set_method(test_cfg, "hybrid")
    out = run_query("MFC-B200DW 용지 걸림 해결 방법", test_cfg, index, "t")
    stages = {s["stage_name"]: s for s in load_trace(out["trace_id"])}

    for name in ("dense_retrieval", "bm25_retrieval", "rrf_fusion"):
        first = _resolve(stages[name]["output_reference"])["results"][0]
        assert first["source_file"] and first["pdf_pages"] and first["text"] and first["chunk_id"]

    included = _resolve(stages["context_assembly"]["output_reference"])["included"]
    assert included and all(c["text"] and c["source_file"] and c["pdf_pages"] and c["token_count"] for c in included)

    llm_in = _resolve(stages["llm_generation"]["input_reference"])
    roles = [m["role"] for m in llm_in["messages"]]
    assert roles[0] == "system" and "user" in roles and any(len(m["content"]) > 50 for m in llm_in["messages"])
    llm_out = _resolve(stages["llm_generation"]["output_reference"])
    assert llm_out["answer"] == out["generation"]["answer"]
    assert {"input_tokens", "cost_usd", "notes", "cached"} <= set(llm_out) and "messages" not in llm_out["request"]
