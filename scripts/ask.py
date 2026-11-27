"""질문 1개 실행 (UI 없이).

    python -m scripts.ask "MFC-L2800DW 용지 걸림 해결 방법" --config configs/baseline.yaml
    python -m scripts.ask "..." --provider mock          # API 키 없이
    python -m scripts.ask "..." --retrieval-only          # LLM 호출 없이 검색만
"""
from __future__ import annotations

import argparse

from app.config import PipelineConfig, index_version_id
from app.pipeline.offline import dataset_version, list_pdfs
from app.pipeline.online import run_query
from app.pipeline.presets import QUICK_METHODS, apply_quick
from app.storage.index_records import latest_index_version, list_indexes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--config", default="configs/baseline.yaml")
    ap.add_argument("--index", help="index_version (기본: 설정에서 계산)")
    ap.add_argument("--provider")
    ap.add_argument("--model")
    ap.add_argument("--method", choices=QUICK_METHODS, help="마지막 검색 단계의 검색 방식")
    ap.add_argument("--retrieval-only", action="store_true")
    ap.add_argument("--no-cache", action="store_true", help="모든 단계 캐시를 끄고 실제로 다시 계산 (순수 지연 시간 측정)")
    a = ap.parse_args()
    cfg = PipelineConfig.from_yaml(a.config)
    if a.provider:
        cfg.generation.op = a.provider
    if a.model:
        cfg.generation.params["model"] = a.model
    if a.method:  # 마지막 검색 단계의 검색기를 바꾼다 (설정 파일의 다른 단계는 그대로)
        cfg = apply_quick(cfg, method=a.method)
    if a.no_cache:
        cfg.cache.enabled = False
    iv = a.index or latest_index_version(index_version_id(cfg, dataset_version(list_pdfs())))
    if iv not in {r["index_version"] for r in list_indexes()}:
        raise SystemExit(f"인덱스 {iv} 가 없습니다. 먼저 python -m scripts.build_index --config {a.config}")
    out = run_query(a.question, cfg, iv, "cli", generate=not a.retrieval_only)
    if out.get("error"):
        print("ERROR:", out["error"])
    print(f"run_id={out['run_id']} trace_id={out['trace_id']} total={out['total_ms']:.0f}ms")
    print("filter:", out["query"]["model_filter"])
    hits = [name for name, c in out.get("cache", {}).items() if c["hit"]]
    print("cache:", "꺼짐" if not cfg.cache.enabled else (f"적중 {', '.join(hits)}" if hits else "적중 없음"))
    for r in out.get("retrieval", [])[:5]:
        print(f"  #{r['rank']} {r['score']:.4f} p{r['pdf_pages']} {r['section_title']} [{r['chunk_id']}]")
    if "final_answer" in out:
        print("\n" + out["final_answer"])
        print("\nvalidation:", out["validation"]["status"], out["validation"]["notes"])


if __name__ == "__main__":
    main()
