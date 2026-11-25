"""Saved post order must survive work compilation and editing."""
from copy import deepcopy

import pytest

from app.config import PipelineConfig
from app.pipeline import stages
from app.pipeline.work_steps import pipeline_config
from app.submission.selection import _compile_work


@pytest.mark.parametrize("post", [
    [{"op": "mmr", "params": {"lambda_": 0.85}}, {"op": "expand_parent", "params": {"level": "parent"}}],
    [{"op": "expand_parent", "params": {"level": "parent"}}, {"op": "mmr", "params": {"lambda_": 0.85}}],
])
def test_work_and_submission_keep_the_saved_post_order(post):
    base = PipelineConfig()
    raw = base.model_dump()
    raw["chunking"] = {"levels": [
        {"name": "parent", "steps": [{"op": "split_pages"}]},
        {"name": "chunk", "within": "parent", "steps": [{"op": "recursive", "params": {"size": 300}}]},
    ]}
    raw["indexes"][0]["level"] = "chunk"
    raw["post"] = post
    cfg = PipelineConfig.model_validate(raw)
    configs = {row["key"]: row["config"] for row in stages.templates(cfg)}
    configs["rerank"] = stages.normalize("rerank", {"step": next(s for s in post if s["op"] == "mmr")})
    work = {"state": {"base": cfg.model_dump(), "configs": configs}}
    expected = [s["op"] for s in post]
    for compiled in (pipeline_config(cfg, configs), _compile_work(work)):
        assert [s.op for s in compiled.post] == expected
        assert next(s for s in compiled.post if s.op == "mmr").params["lambda_"] == 0.85


def test_edit_and_disable_preserve_other_post_operations():
    post = [
        {"op": "expand_parent", "params": {"level": "page"}},
        {"op": "mmr", "params": {"lambda_": 0.85}},
        {"op": "window", "params": {"before": 10, "after": 20}},
    ]
    chosen = {"op": "rerank", "params": {"top_k": 12}}
    changed = stages.apply({"post": deepcopy(post)}, {"rerank": {"step": chosen}})
    assert changed["post"] == [post[0], chosen, post[2]]
    disabled = stages.apply({"post": deepcopy(post)}, {"rerank": {"step": None}})
    assert disabled["post"] == [post[0], post[2]]


def test_enabling_without_an_existing_slot_keeps_the_legacy_insertion_default():
    expand = {"op": "expand_parent", "params": {"level": "page"}}
    chosen = {"op": "mmr", "params": {"lambda_": 0.85}}
    result = stages.apply({"post": [expand]}, {"rerank": {"step": chosen}})
    assert result["post"] == [chosen, expand]
