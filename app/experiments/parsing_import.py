"""Import measured parser benchmarks into Lab's existing Experiment list.

This is NOT a RAG run: no fabricated Run/Trace records, no API/model calls.
Identical metrics can be imported repeatedly without duplicating experiments.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from app.config import PipelineConfig, Step
from app.storage import db
from app.storage.models import Experiment
from app.storage.status import ExperimentStatus


def normalize(metrics: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate a measured parse benchmark and return one record per parser."""
    if not isinstance(metrics, dict):
        raise ValueError("metrics.json은 JSON 객체여야 합니다.")
    fixed = metrics.get("fixed_conditions")
    results = metrics.get("results")
    if not isinstance(fixed, dict) or not isinstance(results, dict):
        raise ValueError("실험 조건 또는 결과가 누락됐습니다.")
    parsers = fixed.get("parsers")
    gold = results.get("p1_gold_24pages_89cases")
    if not isinstance(parsers, dict) or not isinstance(gold, dict):
        raise ValueError("파싱 실험의 파서 목록/Gold 결과가 없습니다.")
    total_obj = gold.get("전체")
    if not isinstance(total_obj, dict):
        raise ValueError("Gold 전체 집계가 없습니다.")
    cases = total_obj.get("cases")
    if type(cases) is not int or not (1 <= cases <= 100000):
        raise ValueError("Gold 사례 수가 유효하지 않습니다.")
    if len(parsers) == 0 or len(parsers) > 16:
        raise ValueError("파서 목록이 비어 있거나 너무 깁니다.")

    output = []
    p2_all = results.get("p2_retrieval_22q", {})
    full = results.get("full_document", {})
    for letter, parser in parsers.items():
        if not isinstance(letter, str) or not isinstance(parser, str) or not parser.isidentifier():
            raise ValueError("파서 식별자가 올바르지 않습니다.")
        key = f"{letter}_{parser}"
        count = total_obj.get(key)
        if not isinstance(count, dict):
            raise ValueError(f"{key} 집계가 없습니다.")
        passed, partial, mix = [count.get(k) for k in ("pass", "partial", "mix")]
        if any(type(n) is not int or n < 0 or n > cases for n in (passed, partial, mix)):
            raise ValueError(f"{key} PASS/PARTIAL/MIX 값이 유효하지 않습니다.")
        if passed + partial + mix > cases:
            raise ValueError(f"{key} 합계가 Gold 사례 수를 초과합니다.")
        kinds = {}
        for kind, vals in gold.items():
            if kind == "전체":
                continue
            if not isinstance(vals, dict) or not isinstance(vals.get(key), dict):
                continue
            kinds[kind] = {"cases": vals.get("cases"), **vals[key]}
        p2_item = p2_all.get(key, {}) if isinstance(p2_all, dict) else {}
        search = p2_item.get("model_filter", {}) if isinstance(p2_item, dict) else {}
        ms = full.get("ms_per_page_inkjet_laser", {}) if isinstance(full, dict) else {}
        output.append({
            "key": key, "parser": parser, "cases": cases,
            "passed": passed, "partial": partial, "mix": mix,
            "kinds": kinds, "search": search if isinstance(search, dict) else {},
            "ms_per_page": ms.get(key) if isinstance(ms, dict) else None,
        })
    return output


def import_metrics(metrics: dict[str, Any], *, source: str, owner: str) -> dict[str, Any]:
    """Idempotent DB import. Import-only: never changes official submission/index."""
    if len(json.dumps(metrics, ensure_ascii=False)) > 1_000_000:
        raise ValueError("결과 JSON이 1MB를 초과합니다.")
    records = normalize(metrics)
    digest = hashlib.sha256(json.dumps(metrics, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    pdfs = metrics["fixed_conditions"].get("pdfs", {})
    pages = sum(v.get("pages", 0) for v in pdfs.values()) if isinstance(pdfs, dict) else 0
    created, existing = [], []
    now = datetime.now(timezone.utc).isoformat()
    with db.transaction() as session:
        for row in records:
            eid = f"exp_pb_{hashlib.sha256((digest + ':' + row['key']).encode()).hexdigest()[:20]}"
            if session.get(Experiment, eid):
                existing.append(eid)
                continue
            cfg = PipelineConfig(parse=Step(op=row["parser"]))
            summary = {
                "benchmark_kind": "parsing",
                "parsing_cases": row["cases"], "parsing_pass": row["passed"],
                "parsing_pass_rate": round(row["passed"] / row["cases"], 4),
                "parsing_partial": row["partial"], "parsing_mix": row["mix"],
            }
            if row["search"]:
                for field in ("hit@5", "mrr@5"):
                    if field in row["search"]:
                        summary[field] = row["search"][field]  # measured BM25 only
            metadata = {
                "kind": "parsing", "parser": row["parser"], "source": source[:240],
                "original_sha256": digest, "kinds": row["kinds"],
                "gold_review": "사람 독립 검수 필요",
                "ms_per_page": row["ms_per_page"], "pdf_pages": pages,
                "p2_search": row["search"],
                "note": "외부 파싱 벤치마크를 가져온 기록. Lab의 Run/Trace를 실행한 것이 아님.",
            }
            session.add(Experiment(
                experiment_id=eid, name=f"파싱 비교 · {row['parser']}",
                owner=owner, created_at=now, purpose="CLI 파싱 품질 벤치마크 결과 가져오기",
                hypothesis="파서별 원문 정보 보존·모델 범위를 비교",
                config_yaml=cfg.to_yaml(), pipeline_config_hash=cfg.config_hash(),
                dataset_name=f"파싱 Gold ({row['cases']}사례)",
                dataset_version=f"import_{digest[:12]}", git_commit_sha=None,
                status=ExperimentStatus.DONE, summary=summary,
                notes={"imported_benchmark": metadata},
            ))
            created.append(eid)
    return {"created": created, "existing": existing, "experiment_ids": created + existing}
