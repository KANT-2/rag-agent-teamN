"""Re-score stored runs without changing SQLite or contacting a model provider.

    python -m app.evaluation.replay --db /path/lab.sqlite3 \
        --dataset data/eval/audit_20261124.jsonl --config-hash b21abc7ae76f \
        --latest-per-question --output /tmp/audit-baseline.json

All recorded outcomes matching the dataset are included, not just refusals.
The audit dataset is a diagnostic cohort, not an unbiased accuracy benchmark.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from app.evaluation.annotations import AnnotatedEvaluationCase, answerability
from app.evaluation.dataset import load_dataset_path, verify_source_fingerprints
from app.evaluation.metrics import aggregate
from app.evaluation.scoring import score_output


def score_saved_database(db_path: str | Path, cases: list[AnnotatedEvaluationCase], *,
                         config_hash: str | None = None, index_version: str | None = None,
                         latest_per_question: bool = False, judgements: dict | None = None) -> dict[str, Any]:
    by_question = {case.question: case for case in cases}
    if len(by_question) != len(cases):
        raise ValueError("Saved-run replay requires unique question text")
    clauses, parameters = [], []
    for column, value in (("pipeline_config_hash", config_hash), ("index_version", index_version)):
        if value is not None:
            clauses.append(f"{column} = ?")
            parameters.append(value)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    connection = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = [dict(r) for r in connection.execute(
            "SELECT run_id,trace_id,question,pipeline_config_hash,index_version,created_at,total_ms,result_path,error "
            "FROM runs" + where + " ORDER BY created_at,run_id", parameters) if r["question"] in by_question]
        if latest_per_question:
            latest = {r["question"]: r for r in rows}
            rows = [latest[c.question] for c in cases if c.question in latest]
        results = []
        for row in rows:
            artifact = connection.execute("SELECT payload FROM artifacts WHERE path=?", (row["result_path"],)).fetchone()
            output = json.loads(artifact["payload"]) if artifact else {"error": "missing_run_artifact"}
            output.setdefault("run_id", row["run_id"])
            output.setdefault("trace_id", row["trace_id"])
            if row["error"]:
                output.setdefault("error", row["error"])
            result = score_output(by_question[row["question"]], output, fallback_latency_ms=row["total_ms"] or 0.0)
            result.update(pipeline_config_hash=row["pipeline_config_hash"], index_version=row["index_version"],
                          created_at=row["created_at"])
            review = (judgements or {}).get(row["run_id"], {})
            if set(review) - {"answer_correct", "response_judgement"}:
                raise ValueError("Review accepts only answer_correct and response_judgement")
            if "response_judgement" in review and review["response_judgement"] not in (None, "answered", "partial", "abstained"):
                raise ValueError("Unknown response judgement")
            if "answer_correct" in review and review["answer_correct"] is not None and type(review["answer_correct"]) is not bool:
                raise ValueError("answer_correct must be boolean or null")
            result.update(review)
            results.append(result)
    finally:
        connection.close()
    matched = {r["question_id"] for r in results}
    configs = sorted({r["pipeline_config_hash"] for r in results})
    return {"dataset_cases": len(cases), "matched_unique_questions": len(matched),
            "missing_question_ids": [c.question_id for c in cases if c.question_id not in matched],
            "selection": {"config_hash": config_hash, "index_version": index_version,
                          "latest_per_question": latest_per_question, "outcomes": "all recorded statuses"},
            "dataset_answerability": dict(Counter(answerability(c) for c in cases)),
            "summary": aggregate(results), "summary_by_config": {
                config: aggregate([r for r in results if r["pipeline_config_hash"] == config]) for config in configs},
            "notes": ["Diagnostic case cohort, not an unbiased overall accuracy estimate.",
                      "Evidence anchors test source text presence, not entailment or model/row binding.",
                      "Partial answers and complete abstentions require response_judgement; declarations alone do not decide this.",
                      "No provider calls, reruns, schema migration, or database writes are performed."],
            "results": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--config-hash")
    parser.add_argument("--index-version")
    parser.add_argument("--latest-per-question", action="store_true")
    parser.add_argument("--judgements", help="JSON map: run_id -> {answer_correct, response_judgement}")
    parser.add_argument("--source-dir", help="Optionally verify audited source hashes against this PDF directory")
    parser.add_argument("--output", help="Report path; default is stdout")
    args = parser.parse_args()
    cases, version = load_dataset_path(args.dataset)
    source_hashes = verify_source_fingerprints(cases, args.source_dir) if args.source_dir else None
    judgements = json.loads(Path(args.judgements).read_text()) if args.judgements else None
    report = score_saved_database(args.db, cases, config_hash=args.config_hash, index_version=args.index_version,
                                  latest_per_question=args.latest_per_question, judgements=judgements)
    report.update(dataset_version=version, dataset_file=args.dataset, verified_source_fingerprints=source_hashes)
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(json.dumps({"output": args.output, "dataset_version": version,
                          "matched_unique_questions": report["matched_unique_questions"], "summary": report["summary"]},
                         ensure_ascii=False))
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
