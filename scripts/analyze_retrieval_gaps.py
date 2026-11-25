"""저장된 단계별 검색 진단에서 Top-k 필수 근거 누락 지점을 요약한다. 외부 호출은 없다."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def analyze(source: Path, *, stage: str = "mmr", top_k: int = 10) -> dict:
    raw = source.read_bytes()
    data = json.loads(raw)
    stages = data["saved_stages"]
    selected = [row for row in stages[stage] if row["n_units"] > 0]
    lookup = {name: {row["question_id"]: row for row in rows} for name, rows in stages.items()}
    current = {row["question_id"]: row for row in data["variants"]["current"]["cases"]}
    cases = []
    def included(rank):
        return rank is not None and rank <= top_k
    for row in selected:
        if included(row["all_units_rank"]):
            continue
        question_id = row["question_id"]
        rows = {name: records[question_id] for name, records in lookup.items()}
        union = set().union(*(set(unit for unit, rank in rows[name]["unit_first_ranks"].items() if rank is not None)
                              for name in ("dense_retrieval", "bm25_retrieval")))
        full = current[question_id].get("full_rank_diagnostic") or {}
        all_units = set().union(*(set(unit for unit, rank in full.get(name, {}).get("unit_first_ranks", {}).items()
                                       if rank is not None) for name in ("dense_all", "bm25_all")))
        ranks = {name: entry["all_units_rank"] for name, entry in rows.items()}
        if len(all_units) < row["n_units"]:
            location = "index_evidence_unconfirmed"
        elif len(union) < row["n_units"]:
            location = "retrieval_candidate_recall"
        elif included(ranks["rrf_fusion"]) and not included(ranks["mmr"]):
            location = "mmr_rank_demoted"
        elif any(included(ranks[name]) for name in ("dense_retrieval", "bm25_retrieval")) and not included(ranks["rrf_fusion"]):
            location = "fusion_rank_demoted"
        else:
            location = "retrieval_rank_below_cutoff"
        cases.append({"question_id": question_id, "required_units": row["n_units"], "stage_all_unit_ranks": ranks,
                      "candidate_union_units": len(union), "full_index_anchor_units": len(all_units),
                      "full_index_ranks": {name: full.get(name, {}).get("all_units_rank") for name in ("dense_all", "bm25_all")},
                      "first_observed_gap": location,
                      "recovered_by_parent_expansion": included(ranks["expand_parent"]),
                      "source_parsing_loss": "not_established", "embedding_quality_cause": "not_established"})
    return {"schema": "team-retrieval-gap-review-v1", "source": str(source),
            "source_sha256": hashlib.sha256(raw).hexdigest(), "source_code_sha": data["code_sha"],
            "source_index_version": data["index_version"], "stage": stage, "top_k": top_k,
            "eligible_questions": len(selected), "missing_questions": len(cases),
            "recovered_by_parent_expansion": sum(row["recovered_by_parent_expansion"] for row in cases),
            "observed_gap_counts": dict(Counter(row["first_observed_gap"] for row in cases)), "cases": cases,
            "limitations": ["저장된 진단을 재집계했으며 최신 운영 요청을 다시 평가한 결과가 아닙니다.",
                "필수 문구·쪽 앵커의 존재와 순위를 측정합니다. 의미적 정답률이나 인과 효과를 증명하지 않습니다.",
                "색인 내 앵커 존재만으로 파싱 구조·모델 범위·청킹·임베딩 품질이 올바르다고 판단하지 않습니다.",
                "개선 설정의 공식 채택에는 동일 평가셋 재현, 근거 완결성·회귀 검토, 팀 검증과 코드 PR이 필요합니다."],
            "new_provider_calls": 0, "production_database_writes": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--stage", default="mmr")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = analyze(args.source, stage=args.stage, top_k=args.top_k)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("eligible_questions", "missing_questions", "recovered_by_parent_expansion", "observed_gap_counts")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
