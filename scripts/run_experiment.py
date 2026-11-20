"""실험 생성 + 즉시 실행 (UI/Worker 없이).

    python -m scripts.run_experiment --config configs/baseline.yaml --dataset smoke --name dense --owner alice
    python -m scripts.run_experiment --config configs/baseline.yaml --dataset smoke --set retrieval.method=hybrid \
        --parent exp_... --name hybrid --owner alice
    python -m scripts.run_experiment --config configs/examples/parent_child.yaml --dataset smoke --name pc \
        --set chunking.levels.child.steps.recursive.params.size=300 --set retrieval.search.top_k=20
    --generate 를 붙이면 LLM 답변까지 생성 (API 비용 발생)

--set 경로: 목록은 번호(0부터), 이름(계층·인덱스·검색 단계), 또는 연산자 이름(steps·retrievers·post)으로 고른다.
빠른 조정: retrieval.method=dense|bm25|hybrid, retrieval.top_k=N, rerank.enabled=true|false (마지막 검색 단계·후처리에 적용)
"""
from __future__ import annotations

import argparse
import json

import yaml

from app.config import PipelineConfig
from app.experiments.runner import create_experiment, run_experiment


QUICK = {"retrieval.method": "method", "retrieval.top_k": "top_k", "rerank.enabled": "rerank",
         "retrieval.use_model_filter": "model_filter"}


def _child(node, seg: str):
    if isinstance(node, list):
        if seg.isdigit():
            return int(seg)
        for i, item in enumerate(node):
            if isinstance(item, dict) and seg in (item.get("name"), item.get("op")):
                return i
        raise KeyError(f"목록에 '{seg}' 이(가) 없습니다")
    return seg


def apply_override(d: dict, dotted: str, quick: dict) -> None:
    key, raw = dotted.split("=", 1)
    value = yaml.safe_load(raw)
    if key in QUICK:
        quick[QUICK[key]] = value
        return
    *path, last = key.split(".")
    for p in path:
        d = d[_child(d, p)]
    d[_child(d, last)] = value


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/baseline.yaml")
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--owner", default="cli")
    ap.add_argument("--parent")
    ap.add_argument("--purpose", default="")
    ap.add_argument("--hypothesis", default="")
    ap.add_argument("--set", action="append", default=[], help="설정 덮어쓰기 예: retrieval.method=hybrid")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--no-cache", action="store_true",
                    help="모든 단계 캐시를 끈다 (지연 시간·모델 비교 실험에서 순수 실행 시간 측정). 설정 해시는 바뀌지 않는다")
    a = ap.parse_args()
    data = PipelineConfig.from_yaml(a.config).model_dump()
    quick: dict = {}
    for s in a.set:
        apply_override(data, s, quick)
    data["name"] = a.name
    cfg = PipelineConfig.model_validate(data)
    if quick:
        from app.pipeline.presets import apply_quick

        cfg = apply_quick(cfg, **quick)
    if a.no_cache:
        cfg.cache.enabled = False
    exp = create_experiment(a.name, a.owner, cfg, a.dataset, a.purpose, a.hypothesis, a.parent, a.repeats, a.generate)
    print("experiment_id =", exp)
    summary = run_experiment(exp, progress=lambda m: print("·", m, flush=True))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
