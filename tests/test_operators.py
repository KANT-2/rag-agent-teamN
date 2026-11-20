"""연산자 방식 파이프라인: 계층 청킹·계보, 다단계 검색(범위), 확장, 프리셋, 직접 등록한 연산자, 설정 검사."""
from __future__ import annotations

import pytest
from pydantic import BaseModel, Field, ValidationError

from app import operators
from app.config import ChunkConfig, ParseConfig, PipelineConfig
from app.core.chunking.chunkers import legacy_chunk_stream
from app.core.chunking.levels import build_levels
from app.core.chunking.stream import build_stream
from app.core.parsing.pymupdf_parser import parse_pdf
from app.experiments.runner import diff_config
from app.observability.tracer import load_trace
from app.pipeline.index_store import load_index
from app.pipeline.offline import build_index
from app.pipeline.online import run_query
from app.pipeline.presets import apply_quick, presets
from app.storage.artifacts import read_jsonl


def _v2(test_cfg, **parts):
    d = test_cfg.model_dump()
    d.update(parts)
    return PipelineConfig.model_validate(d)


def _embedder(test_cfg):
    return test_cfg.indexes[0].embedder.model_dump()


def _stream(lab_env):
    return build_stream(*parse_pdf(lab_env / "data" / "pdfs" / "sample_manual.pdf", ParseConfig()))


# ---------------------------------------------------------------------------
# 청킹
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["fixed", "recursive", "section", "page"])
def test_v1_methods_produce_identical_chunks_through_operators(lab_env, method):
    stream = _stream(lab_env)
    cc = ChunkConfig(method=method, chunk_size=120, chunk_overlap=20)
    cfg = PipelineConfig.model_validate({"chunk": cc.model_dump()})
    old = [c.model_dump() for c in legacy_chunk_stream(stream, cc)]
    new = [c.model_dump() for c in build_levels(stream, cfg.chunking, cfg.legacy_index().chunk)]
    assert old == new


def test_chunk_operators_compose_and_respect_boundaries(lab_env):
    stream = _stream(lab_env)
    spec = PipelineConfig.model_validate({"version": 2, "chunking": {"levels": [{"name": "chunk", "steps": [
        {"op": "split_sections"}, {"op": "split_regex", "params": {"pattern": r"^\d+\. "}},
        {"op": "sentences", "params": {"size": 60, "unit": "chars"}},
        {"op": "merge_small", "params": {"min_size": 15}}]}]}}).chunking
    units = build_levels(stream, spec)
    sections = stream.section_starts + [len(stream.text)]
    for u in units:  # 섹션 경계를 넘는 청크가 없다
        assert any(a <= u.char_start and u.char_end <= b for a, b in zip(sections, sections[1:]))
    # 절차 번호 앞에서 잘렸다: '2. ' 로 시작하는 청크가 있다
    assert any(u.text.startswith("2.") for u in units)
    # 토큰 단위도 된다
    tok = PipelineConfig.model_validate({"version": 2, "chunking": {"levels": [{"name": "chunk", "steps": [
        {"op": "fixed", "params": {"size": 8, "overlap": 2, "unit": "tokens"}}]}]}}).chunking
    assert all(u.token_count <= 9 for u in build_levels(stream, tok))


def test_bad_chunk_params_are_rejected_with_readable_messages():
    with pytest.raises(ValidationError, match="겹침은 크기보다 작아야"):
        PipelineConfig.model_validate({"version": 2, "chunking": {"levels": [{"name": "chunk", "steps": [
            {"op": "recursive", "params": {"size": 100, "overlap": 100}}]}]}})
    with pytest.raises(ValidationError, match="정규식 오류"):
        PipelineConfig.model_validate({"version": 2, "chunking": {"levels": [{"name": "chunk", "steps": [
            {"op": "split_regex", "params": {"pattern": "("}}]}]}})
    with pytest.raises(ValidationError, match="연산자가 없습니다"):
        PipelineConfig.model_validate({"version": 2, "chunking": {"levels": [{"name": "chunk", "steps": [
            {"op": "nope"}]}]}})


# ---------------------------------------------------------------------------
# 계층·계보 + 부모 확장
# ---------------------------------------------------------------------------
def _parent_child(test_cfg):
    return _v2(
        test_cfg,
        chunking={"levels": [
            {"name": "parent", "steps": [{"op": "split_sections"}]},
            {"name": "child", "within": "parent", "steps": [{"op": "recursive", "params": {"size": 60, "overlap": 0}}]}]},
        indexes=[{"name": "child", "level": "child", "represent": {"op": "text"}, "embedder": _embedder(test_cfg)}],
        retrieval=[{"name": "search", "retrievers": [{"op": "dense", "params": {"index": "child"}},
                                                     {"op": "bm25", "params": {"index": "child"}}],
                    "fuse": {"op": "rrf"}, "top_k": 6}],
        post=[{"op": "expand_parent"}])


def test_parent_child_lineage_and_parent_expansion(lab_env, test_cfg):
    cfg = _parent_child(test_cfg)
    assert cfg.legacy() is None and "chunking" in cfg.index_key()
    meta = build_index(cfg)
    idx = load_index(meta.index_version)
    parents, children = idx.level_units("parent"), idx.level_units("child")
    assert parents and len(children) > len(parents)
    for c in children:  # 자식 ⊂ 부모, 계보가 양방향으로 이어져 있다
        p = idx.by_id[c.parent_id]
        assert c.chunk_id in p.child_ids and p.char_start <= c.char_start and c.char_end <= p.char_end
    # 벡터 행 ↔ 청크 ↔ 원문 위치 (자식만 임베딩)
    manifest = read_jsonl(f"indexes/{meta.index_version}/vector_manifest.jsonl")
    assert len(manifest) == len(children) and all(m["level"] == "child" and m["parent_id"] for m in manifest)

    out = run_query("MFC-B200DW 용지 걸림 해결 방법", cfg, meta.index_version, "t")
    assert "error" not in out, out.get("error")
    assert out["retrieval"] and all(r["level"] == "parent" and r["expanded_from"] for r in out["retrieval"])
    assert len({r["chunk_id"] for r in out["retrieval"]}) == len(out["retrieval"])  # 같은 부모는 한 번
    assert out["context"][0]["expanded_from"]
    stages = {s["stage_name"]: s for s in load_trace(out["trace_id"])}
    assert stages["expand_parent"]["depends_on"] == ["rrf_fusion"]
    assert set(stages["rrf_fusion"]["depends_on"]) == {"dense_retrieval", "bm25_retrieval"}
    assert stages["expand_parent"]["operator"] == "post.expand_parent"


def test_two_stage_search_stays_inside_coarse_scope(lab_env, test_cfg):
    emb = _embedder(test_cfg)
    cfg = _v2(
        test_cfg,
        chunking={"levels": [
            {"name": "section", "steps": [{"op": "split_sections"}]},
            {"name": "chunk", "within": "section", "steps": [{"op": "recursive", "params": {"size": 60, "overlap": 0}}]}]},
        indexes=[{"name": "toc", "level": "section", "represent": {"op": "title"}, "embedder": emb},
                 {"name": "chunk", "level": "chunk", "represent": {"op": "text"}, "embedder": emb}],
        retrieval=[{"name": "coarse", "retrievers": [{"op": "bm25", "params": {"index": "toc"}}], "top_k": 1},
                   {"name": "fine", "retrievers": [{"op": "dense", "params": {"index": "chunk"}},
                                                   {"op": "bm25", "params": {"index": "chunk"}}],
                    "fuse": {"op": "weighted"}, "top_k": 5, "scope": "coarse", "use_model_filter": False}])
    iv = build_index(cfg).index_version
    out = run_query("무선 LAN 설정 SSID", cfg, iv, "t", generate=False)
    assert "error" not in out, out.get("error")
    coarse = out["retrieval_stages"]["coarse"]
    assert len(coarse) == 1 and coarse[0]["level"] == "section"
    idx = load_index(iv)
    assert out["retrieval"] and all(idx.by_id[r["chunk_id"]].parent_id == coarse[0]["chunk_id"] for r in out["retrieval"])
    stages = {s["stage_name"]: s for s in load_trace(out["trace_id"])}
    assert {"coarse/bm25_retrieval", "fine/dense_retrieval", "fine/bm25_retrieval", "fine/weighted_fusion"} <= set(stages)
    assert "coarse/bm25_retrieval" in stages["fine/dense_retrieval"]["depends_on"]  # 범위로 이어진 갈래


def test_section_and_neighbor_expansion_use_source_text(lab_env, test_cfg):
    base = test_cfg.model_dump()
    base["chunking"]["levels"][0]["steps"] = [{"op": "split_sections"}, {"op": "recursive", "params": {"size": 50, "overlap": 0}}]
    for post, method in (([{"op": "expand_section"}], "expand_section"),
                         ([{"op": "expand_neighbors", "params": {"window": 1}}], "expand_neighbors")):
        cfg = PipelineConfig.model_validate({**base, "post": post})
        iv = build_index(cfg).index_version
        out = run_query("TS-05 오류", cfg, iv, "t", generate=False)
        assert out["retrieval"], out.get("error")
        top = out["retrieval"][0]
        assert top["retrieval_method"] == method and top["expanded_from"]
        assert len(top["text"]) >= len(load_index(iv).by_id[top["expanded_from"][0]].text)


def test_invalid_combinations_are_caught_before_running(test_cfg):
    with pytest.raises(ValidationError, match="부모 계층이 없습니다"):
        _v2(test_cfg, post=[{"op": "expand_parent"}])
    with pytest.raises(ValidationError, match="범위로 쓸 단계"):
        _v2(test_cfg, retrieval=[{"name": "fine", "retrievers": [{"op": "dense"}], "scope": "coarse"}])
    with pytest.raises(ValidationError, match="융합 방법"):
        _v2(test_cfg, retrieval=[{"name": "s", "retrievers": [{"op": "dense"}, {"op": "bm25"}]}])
    with pytest.raises(ValidationError, match="임베딩이 없어서"):
        _v2(test_cfg, indexes=[{"name": "chunk", "level": "chunk", "represent": {"op": "text"}, "embedder": None}])


# ---------------------------------------------------------------------------
# 프리셋·빠른 조정·차이·직접 등록
# ---------------------------------------------------------------------------
def test_presets_validate_and_quick_changes_map_to_v1(test_cfg):
    ids = [p["id"] for p in presets(test_cfg)]
    assert ids[:4] == ["flat", "hybrid_rerank", "parent_child", "two_stage"]
    hybrid = apply_quick(test_cfg, method="hybrid", rerank=True)
    legacy = hybrid.legacy()  # 빠른 조정 결과가 v1 으로 표현되면 예전 해시와 같다
    assert legacy is not None and legacy.retrieval.method == "hybrid" and legacy.rerank.enabled
    diff = diff_config(test_cfg.model_dump(), apply_quick(test_cfg, method="bm25").model_dump())
    assert diff == {"retrieval.search.retrievers": [["dense"], ["bm25"]]}


def test_a_new_operator_file_is_picked_up_everywhere(lab_env, test_cfg):
    """새 기법 = @operator 로 등록한 함수 하나. 설정 검사·실행·Trace·목록에 자동으로 붙는다."""
    class Params(BaseModel):
        keep: int = Field(1, ge=1, le=5, title="남길 개수")

    @operator_reg("post", "keep_first_test", "앞의 N개만 (테스트)", Params)
    def keep_first(hits, p, ctx):
        return hits[:p.keep]

    try:
        cfg = _v2(test_cfg, post=[{"op": "keep_first_test", "params": {"keep": 2}}])
        assert cfg.post[0].params == {"keep": 2}
        with pytest.raises(ValidationError, match="남길 개수"):
            _v2(test_cfg, post=[{"op": "keep_first_test", "params": {"keep": 9}}])
        iv = build_index(cfg).index_version
        out = run_query("토너 교체", cfg, iv, "t", generate=False)
        assert len(out["retrieval"]) == 2
        assert "keep_first_test" in {s["stage_name"] for s in load_trace(out["trace_id"])}
        assert any(o["name"] == "keep_first_test" for o in operators.catalog())
    finally:
        operators._REGISTRY.pop(("post", "keep_first_test"), None)


operator_reg = operators.operator


def test_custom_prompt_operator(lab_env, test_cfg):
    cfg = _v2(test_cfg, prompt={"op": "custom", "params": {"system": "짧게 답하세요.",
                                                           "user_template": "질문: {question}\n근거:\n{context}"}})
    iv = build_index(cfg).index_version
    out = run_query("토너 교체", cfg, iv, "t")
    assert out["messages"][0]["content"] == "짧게 답하세요." and out["messages"][1]["content"].startswith("질문: 토너 교체")
    with pytest.raises(ValidationError, match="question"):
        _v2(test_cfg, prompt={"op": "custom", "params": {"user_template": "{context}"}})


def test_chunk_lab_preview_and_resolve_api(lab_env, test_cfg):
    from fastapi.testclient import TestClient

    from app.api import web
    from app.api.main import app

    cfg = _parent_child(test_cfg)
    res = web.preview_chunks(web.ChunkPreview(filename="sample_manual.pdf", page=2,
                                              parse={"op": "pymupdf"}, chunking=cfg.chunking.model_dump()))
    assert res["levels"] == ["parent", "child"] and res["by_level"]["parent"] and res["by_level"]["child"]
    assert res["level_stats"]["child"]["with_parent"] == res["level_stats"]["child"]["count"]

    ok = web.resolve_config(web.ResolveRequest(config=cfg.model_dump()))
    assert ok["ok"] and ok["index_status"] is None and ok["levels"] == ["parent", "child"]
    index_version = build_index(cfg).index_version
    assert web.resolve_config(web.ResolveRequest(config=cfg.model_dump()))["index_status"] == "ready"
    bad = web.resolve_config(web.ResolveRequest(config={**cfg.model_dump(), "post": [{"op": "expand_parent", "params": {"level": "nope"}}]}))
    assert not bad["ok"] and "부모" in bad["errors"][0]

    request = {"config": test_cfg.model_dump(), "index_version": index_version, "quick": {"method": "bm25"}}
    client = TestClient(app)
    preview = client.post("/api/config/resolve", json=request).json()
    result = client.post("/api/labs/retrieval", json={**request, "question": "용지 걸림"})
    assert result.status_code == 200
    assert result.json()["config"] == preview["config"]
    assert result.json()["retrieval"] and all(hit["retrieval_method"] == "bm25" for hit in result.json()["retrieval"])
