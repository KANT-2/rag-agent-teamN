"""설정 프리셋과 빠른 조정.

프리셋 = 자주 쓰는 연산자 조합. 화면에서 하나 고른 뒤 단계를 더하거나 값을 바꿔 실험한다.
파싱·임베딩·답변 생성 설정은 기준 설정에서 그대로 가져온다 (구조만 바꾼다).
"""
from __future__ import annotations

import copy
from typing import Any

from pydantic import ValidationError

from app import operators
from app.config import ChunkingSpec, PipelineConfig, baseline_config
from app.pipeline.validation import is_reference_mismatch

CANDIDATES = 30      # 합치거나 재정렬하기 전에 검색기마다 가져오는 후보 수
RRF_K = 60           # RRF 순위 완만도 (Cormack et al. 2009 기본값)
RERANK_POOL = 20     # 재정렬을 켤 때 1차 검색이 넘기는 최소 후보 수
CROSS_ENCODER_OPS = ("rerank", "rerank_rrf")
FINAL_TOP_K = 10     # 마지막 검색 단계의 기본 결과 수
COARSE_TOP_K = 3     # 2단계 검색에서 먼저 고르는 섹션 수


def _base(cfg: PipelineConfig) -> dict[str, Any]:
    d = cfg.model_dump()
    d["embedder"] = next((ix["embedder"] for ix in d["indexes"] if ix.get("embedder")), None)
    return d


def _rec(size: int, overlap: int) -> dict:
    return {"op": "recursive", "params": {"size": size, "overlap": overlap}}


def _dense(index: str, top_k: int | None = None) -> dict:
    return {"op": "dense", "params": {"index": index, **({"top_k": top_k} if top_k else {})}}


def _bm25(index: str, top_k: int | None = None) -> dict:
    return {"op": "bm25", "params": {"index": index, **({"top_k": top_k} if top_k else {})}}


def _rrf() -> dict:
    return {"op": "rrf", "params": {"k": RRF_K}}


def _finish(base: dict, **parts: Any) -> dict:
    out = {k: v for k, v in base.items() if k not in ("embedder",)}
    out.update(parts)
    return out


def flat(base: dict) -> dict:
    return _finish(base)


def hybrid_rerank(base: dict) -> dict:
    ix = base["indexes"][0]["name"]
    return _finish(base, retrieval=[{"name": "search", "retrievers": [_dense(ix, CANDIDATES), _bm25(ix, CANDIDATES)],
                                     "fuse": _rrf(), "top_k": RERANK_POOL}],
                   post=[{"op": "rerank", "params": {"top_k": FINAL_TOP_K}}])


def parent_child(base: dict) -> dict:
    return _finish(
        base,
        chunking={"skip_front_matter": True, "levels": [
            {"name": "parent", "steps": [{"op": "split_sections"}, _rec(3000, 0)]},
            {"name": "child", "within": "parent", "steps": [{"op": "split_model_blocks"}, _rec(400, 80),
                                                            {"op": "merge_small", "params": {"min_size": 80}}]},
        ]},
        indexes=[{"name": "child", "level": "child", "represent": {"op": "text"}, "embedder": base["embedder"]}],
        retrieval=[{"name": "search", "retrievers": [_dense("child", CANDIDATES), _bm25("child", CANDIDATES)],
                    "fuse": _rrf(), "top_k": FINAL_TOP_K}],
        post=[{"op": "expand_parent"}],
        context={"op": "budget", "params": {"top_k": 4, "max_tokens": 6000}},
    )


def two_stage(base: dict, represent: dict | None = None) -> dict:
    """목차(섹션)로 먼저 고르고(coarse) 그 섹션 안의 작은 청크에서 찾는다(fine) — toc_routed."""
    return _finish(
        base,
        chunking={"skip_front_matter": True, "levels": [
            {"name": "section", "steps": [{"op": "split_sections"}]},
            {"name": "chunk", "within": "section", "steps": [{"op": "split_model_blocks"}, _rec(500, 80)]},
        ]},
        indexes=[
            {"name": "toc", "level": "section", "represent": represent or {"op": "lead", "params": {"chars": 300}},
             "embedder": base["embedder"]},
            {"name": "chunk", "level": "chunk", "represent": {"op": "text"}, "embedder": base["embedder"]},
        ],
        retrieval=[
            {"name": "coarse", "retrievers": [_dense("toc", FINAL_TOP_K), _bm25("toc", FINAL_TOP_K)],
             "fuse": _rrf(), "top_k": COARSE_TOP_K},
            {"name": "fine", "retrievers": [_dense("chunk", CANDIDATES), _bm25("chunk", CANDIDATES)],
             "fuse": _rrf(), "top_k": FINAL_TOP_K, "scope": "coarse"},
        ],
        post=[],
    )


def summary_two_stage(base: dict) -> dict:
    """요약 모델은 기준 설정의 답변 생성 모델과 같게 둔다 (설정에 모델명이 그대로 남는다)."""
    return two_stage(base, {"op": "llm_summary", "params": {"model": base["generation"]["params"].get("model", "")}})


PRESETS = [
    ("flat", "기본 (한 계층 · 벡터 검색)", "섹션 경계 안에서 600자 청크를 만들고 벡터 검색합니다.", flat),
    ("hybrid_rerank", "하이브리드 + 재정렬", "벡터·BM25 결과를 RRF 로 합친 뒤 Cross-encoder 로 다시 정렬합니다.", hybrid_rerank),
    ("parent_child", "부모-자식 (작게 찾고 크게 넘기기)",
     "섹션 안 3000자 부모와 400자 자식을 만들고, 자식으로 찾은 뒤 부모를 문맥으로 넘깁니다.", parent_child),
    ("two_stage", "2단계 (목차로 고르고 안에서 찾기)",
     "섹션의 제목·앞부분으로 섹션 3개를 먼저 고르고, 그 섹션의 작은 청크 안에서만 찾습니다 (toc_routed).", two_stage),
    ("summary_two_stage", "2단계 + LLM 요약 인덱스",
     "2단계와 같지만 섹션을 LLM 요약으로 색인합니다. 빌드 때 섹션 수만큼 LLM 을 부릅니다 (비용).", summary_two_stage),
]


def presets(base: PipelineConfig | None = None) -> list[dict[str, Any]]:
    b = _base(base or PipelineConfig())
    out = []
    for pid, label, desc, fn in PRESETS:
        cfg = PipelineConfig.model_validate(fn(copy.deepcopy(b)))
        out.append({"id": pid, "label": label, "description": desc, "config": cfg.model_dump()})
    return out


def presets_for_config(config: dict[str, Any]) -> list[dict[str, Any]]:
    """편집 중인 설정(비었으면 기준 설정)에 프리셋 구조를 적용한다. 설정이 틀리면 ValueError(ValidationError)."""
    return presets(PipelineConfig.model_validate(config) if config else baseline_config())


QUICK_METHODS = ("dense", "bm25", "hybrid")  # 빠른 조정의 검색 방식: 벡터 / BM25 / 둘을 RRF 로 합치기


def apply_quick(cfg: PipelineConfig, *, method: str | None = None, top_k: int | None = None,
                rerank: bool | None = None, model_filter: bool | None = None) -> PipelineConfig:
    """화면의 빠른 조정(검색 방식·Top-K·재정렬·모델 필터)을 마지막 검색 단계와 후처리에 적용한다."""
    d = cfg.model_dump()
    stage = d["retrieval"][-1]
    if method:
        if method not in QUICK_METHODS:
            raise ValueError(f"검색 방식은 {', '.join(QUICK_METHODS)} 중 하나입니다")
        index = stage["retrievers"][0]["params"]["index"]
        by = {r["op"]: r for r in stage["retrievers"]}
        embedded = {ix["name"] for ix in d["indexes"] if ix.get("embedder")}
        dense_ix = index if index in embedded else next(iter(embedded), None)
        dense = by.get("dense") or (_dense(dense_ix) if dense_ix else None)
        bm25 = by.get("bm25") or _bm25(index)
        if method == "dense":
            if dense is None:
                raise ValueError("임베딩이 있는 인덱스가 없어 벡터 검색을 쓸 수 없습니다")
            stage["retrievers"], stage["fuse"] = [dense], None
        elif method == "bm25":
            stage["retrievers"], stage["fuse"] = [bm25], None
        else:
            if dense is None:
                raise ValueError("임베딩이 있는 인덱스가 없어 하이브리드 검색을 쓸 수 없습니다")
            n = max(CANDIDATES, stage["top_k"])
            for r in (dense, bm25):
                r["params"]["top_k"] = r["params"].get("top_k") or n
            stage["retrievers"], stage["fuse"] = [dense, bm25], stage.get("fuse") or _rrf()
    rr = next((s for s in d["post"] if s["op"] in CROSS_ENCODER_OPS), None)
    if top_k:
        if rr is not None:
            rr["params"]["top_k"] = top_k
            if rr["op"] == "rerank_rrf" and rr["params"].get("first_stage_floor") is not None:
                rr["params"]["min_results"] = min(rr["params"]["min_results"], top_k)
            stage["top_k"] = max(stage["top_k"], top_k)
        else:
            stage["top_k"] = top_k
    if rerank is not None:
        if rerank and rr is None:
            want = top_k or stage["top_k"]
            stage["top_k"] = max(stage["top_k"], RERANK_POOL)
            d["post"].insert(0, {"op": "rerank", "params": {"top_k": want}})
        elif not rerank and rr is not None:
            d["post"] = [s for s in d["post"] if s["op"] not in CROSS_ENCODER_OPS]
    if model_filter is not None:
        stage["use_model_filter"] = model_filter
    return PipelineConfig.model_validate(d)


# ---------------------------------------------------------------------------
# 인덱스에 맞추기
# ---------------------------------------------------------------------------
def default_online(d: dict[str, Any]) -> dict[str, Any]:
    """인덱스 구조(청킹 계층·인덱스)에 맞는 기본 검색 단계: 인덱스마다 검색기 하나(임베딩이 있으면 벡터, 없으면 BM25).
    맨 아래 계층 인덱스와 그 위 계층 인덱스가 함께 있으면 2단계(coarse → fine)."""
    chunking = ChunkingSpec.model_validate(d["chunking"])
    leaf = chunking.levels[-1].name

    def retriever(ix: dict) -> dict:
        return _dense(ix["name"]) if ix.get("embedder") else _bm25(ix["name"])

    leaf_ix = next((ix for ix in d["indexes"] if ix["level"] == leaf), None)
    coarse_ix = next((ix for ix in d["indexes"] if ix["level"] in chunking.ancestors(leaf)), None)
    if leaf_ix is not None and coarse_ix is not None:
        return {"retrieval": [{"name": "coarse", "retrievers": [retriever(coarse_ix)], "top_k": COARSE_TOP_K},
                              {"name": "fine", "retrievers": [retriever(leaf_ix)], "top_k": FINAL_TOP_K,
                               "scope": "coarse"}]}
    ix = leaf_ix or d["indexes"][0]
    return {"retrieval": [{"name": "search", "retrievers": [retriever(ix)], "top_k": FINAL_TOP_K}]}


def bind_to_index(cfg: PipelineConfig, pipeline: dict[str, Any]) -> tuple[PipelineConfig, list[str]]:
    """실행 설정의 인덱스 부분(파싱·청킹·인덱스)을 실제로 쓰는 인덱스의 것으로 바꾼다 (기록되는 설정 = 실제 실행).
    검색 단계가 그 인덱스에 없는 인덱스·계층을 가리키면 인덱스 구조에 맞는 기본 검색 단계로 바꾸고 알려 준다."""
    d = cfg.model_dump()
    d.update({k: pipeline[k] for k in ("parse", "chunking", "indexes")})
    try:
        return PipelineConfig.model_validate(d), []
    except ValidationError as exc:
        if not is_reference_mismatch(exc):
            raise
    notes = ["검색 단계가 이 인덱스에 없는 인덱스·계층을 가리켜서, 인덱스 구조에 맞는 기본 검색 단계로 바꿨습니다."]
    d.update(default_online(d))
    try:
        return PipelineConfig.model_validate(d), notes
    except ValidationError as exc:
        if not is_reference_mismatch(exc):
            raise
    d["post"] = [s for s in d["post"] if operators.get("post", s["op"]).result_level == "keep"]
    notes.append("인덱스 구조와 맞지 않는 후처리(확장)를 뺐습니다.")
    return PipelineConfig.model_validate(d), notes
