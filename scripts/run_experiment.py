"""실험 생성 + 즉시 실행 (UI/Worker 없이).

    python -m scripts.run_experiment --config configs/baseline.yaml --dataset smoke --name dense --owner alice
    python -m scripts.run_experiment --config configs/baseline.yaml --dataset smoke --method hybrid \
        --parent exp_... --name hybrid --owner alice
    python -m scripts.run_experiment --config configs/examples/parent_child.yaml --dataset smoke --name pc \
        --set chunking.levels.child.steps.recursive.params.size=300 --set retrieval.search.top_k=20
    --generate 를 붙이면 LLM 답변까지 생성 (API 비용 발생)

--set 경로: 목록은 번호(0부터), 이름(계층·인덱스·검색 단계), 또는 연산자 이름(steps·retrievers·post)으로 고른다.
빠른 조정(마지막 검색 단계·후처리에 적용): --method dense|bm25|hybrid, --top-k N, --rerank / --no-rerank
"""
from __future__ import annotations

import argparse
import json

import yaml

from app.config import PipelineConfig
from app.experiments.runner import create_experiment, run_experiment
from app.pipeline.presets import QUICK_METHODS, apply_quick


def _child(node, seg: str):
    if isinstance(node, list):
        if seg.isdigit():
            return int(seg)
        for i, item in enumerate(node):
            if isinstance(item, dict) and seg in (item.get("name"), item.get("op")):
                return i
        raise KeyError(f"목록에 '{seg}' 이(가) 없습니다")
    return seg


def apply_override(d: dict, dotted: str) -> None:
    key, raw = dotted.split("=", 1)
    value = yaml.safe_load(raw)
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
    ap.add_argument("--set", action="append", default=[],
                    help="설정 덮어쓰기 예: retrieval.search.top_k=20")
    ap.add_argument("--method", choices=QUICK_METHODS, help="마지막 검색 단계의 검색 방식")
    ap.add_argument("--top-k", type=int, help="최종 결과 수 (재정렬이 있으면 재정렬 결과 수)")
    ap.add_argument("--rerank", action=argparse.BooleanOptionalAction, help="Cross-encoder 재정렬 켜기/끄기")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--no-cache", action="store_true",
                    help="모든 단계 캐시를 끈다 (지연 시간·모델 비교 실험에서 순수 실행 시간 측정). 설정 해시는 바뀌지 않는다")
    a = ap.parse_args()
    data = PipelineConfig.from_yaml(a.config).model_dump()
    for s in a.set:
        apply_override(data, s)
    data["name"] = a.name
    cfg = apply_quick(PipelineConfig.model_validate(data), method=a.method, top_k=a.top_k, rerank=a.rerank)
    if a.no_cache:
        cfg.cache.enabled = False
    exp = create_experiment(a.name, a.owner, cfg, a.dataset, a.purpose, a.hypothesis, a.parent, a.repeats, a.generate)
    print("experiment_id =", exp)
    summary = run_experiment(exp, progress=lambda m: print("·", m, flush=True))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
