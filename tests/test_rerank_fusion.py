from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import operators
from app.config import PipelineConfig
from app.core.reranking import cross_encoder
from app.learning.traces import snapshot_configs
from app.pipeline import stages
from app.pipeline.presets import apply_quick
from app.schemas.models import RerankResult, SearchResult


def hits(count, passing):
    return [SearchResult(
        chunk_id=str(i), document_id="manual", source_file="manual.pdf", pdf_page=i,
        section_title="용지함", text=f"용지함 {i}", rank=i,
        score=0.125 if i <= passing else 0.1, retrieval_method="hybrid_rrf",
    ) for i in range(1, count + 1)]


@pytest.fixture
def scored_pairs(monkeypatch):
    seen = []

    def reverse_order(query, candidates, model):
        seen.extend(candidates)
        n = len(candidates)
        return [RerankResult(chunk_id=cid, original_rank=n - i, new_rank=i + 1,
                             rerank_score=float(n - i), rank_change=n - 2 * i - 1)
                for i, (cid, _) in enumerate(reversed(candidates))]

    monkeypatch.setattr(cross_encoder, "rerank", reverse_order)
    return seen


@pytest.mark.parametrize(("passing", "expected"), [(0, 7), (7, 7), (8, 8), (100, 8)])
def test_scores_entire_pool_before_limiting_evidence(scored_pairs, passing, expected):
    pool = hits(200, passing)
    op = operators.get("post", "rerank_rrf")
    params = op.parse({"text": "body", "rerank_weight": 1, "top_k": 8, "first_stage_floor": 0.125})
    ctx = SimpleNamespace(query=SimpleNamespace(normalized="용지함 설정"), note={})
    selected = op.fn(pool, params, ctx)
    assert len(scored_pairs) == 200
    assert [r.chunk_id for r in selected] == [str(i) for i in range(200, 200 - expected, -1)]
    assert [r.rank for r in selected] == list(range(1, expected + 1))
    assert selected[0].details["original_rank"] == 200
    assert selected[0].details["first_stage_score"] == 0.1
    assert selected[0].details["cross_encoder_rank"] == 1
    assert ctx.note["rerank_fusion"] == {"candidates": 200, "returned": expected, "above_first_stage_floor": passing}


def test_fusion_keeps_source_order_on_ties_and_accepts_small_candidate_sets(scored_pairs):
    op = operators.get("post", "rerank_rrf")
    ctx = SimpleNamespace(query=SimpleNamespace(normalized="용지함"), note={})
    pool = hits(2, 0)
    p = op.parse({"text": "body", "rerank_weight": 0.5, "first_stage_floor": 0.125})
    selected = op.fn(pool, p, ctx)
    assert [r.chunk_id for r in selected] == ["1", "2"]
    assert selected[0].score == pytest.approx((1 / 11 + 1 / 12) / 2)
    assert selected[0].details["rank_change"] == 0
    assert selected[0].details["cross_encoder_rank"] == 2
    assert op.fn([], p, ctx) == []
    # A fixed top-k works independently of the optional first-stage cutoff.
    fixed = op.parse({"text": "body", "rerank_weight": 0, "top_k": 1})
    assert [r.chunk_id for r in op.fn(pool, fixed, ctx)] == ["1"]
    with pytest.raises(ValidationError):
        op.parse({"top_k": 5, "min_results": 7, "first_stage_floor": 0.125})


def test_workbench_can_enable_and_remove_fused_reranking():
    step = {"op": "rerank_rrf", "params": {"rerank_weight": 0.45}}
    choice = stages.normalize("rerank", {"step": step})
    cfg = stages.apply(PipelineConfig().model_dump(), {"rerank": choice})
    assert cfg["post"][0] == choice["step"]
    cleared = stages.apply(cfg, {"rerank": {"step": None}})
    assert all(s["op"] != "rerank_rrf" for s in cleared["post"])


def test_trace_and_quick_search_preserve_wide_candidate_pool():
    cfg = PipelineConfig().model_dump()
    cfg["retrieval"][-1]["top_k"] = 100
    cfg["post"] = [{"op": "rerank_rrf", "params": {"top_k": 8, "first_stage_floor": 0.125}}]
    source = PipelineConfig.model_validate(cfg)
    assert snapshot_configs(source.model_dump())["rerank"]["step"] == source.post[0].model_dump()
    turned_on = apply_quick(source, rerank=True)
    assert turned_on.post == source.post
    resized = apply_quick(source, top_k=5)
    assert resized.retrieval[-1].top_k == 100
    assert [(step.op, step.params["top_k"], step.params["min_results"]) for step in resized.post] == [
        ("rerank_rrf", 5, 5),
    ]
    assert not apply_quick(source, rerank=False).post
