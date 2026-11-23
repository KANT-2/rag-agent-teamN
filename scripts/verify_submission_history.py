"""이관한 실요청의 원문·참조·벡터·사용자 키와 현재 API 조회를 검증한다. 외부 LLM은 호출하지 않는다."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
from sqlalchemy import func, select

from app.api.auth import current_owner
from app.api.routes import artifacts, indexes, runs
from app.config import get_settings
from app.pipeline.index_store import ensure_vector_index, load_index, vector_preview
from app.storage import db, personal_openai
from app.storage.artifacts import read_bytes, read_json
from app.storage.models import ApiKey, Artifact, Base, IndexVersionRecord, PersonalOpenAIKey, Run
from app.submission.grading_key import grading_openai_key
from scripts.migrate_submission_history import plan_migration


def verify(source: Path, submission_id: str, expected_runs: int, *, restore_vectors: bool = False) -> dict:
    plan = plan_migration(source, submission_id, expected_runs)
    counts = {table.name: db.scalar(select(func.count()).select_from(table)) for table in Base.metadata.sorted_tables}
    if counts["runs"] != expected_runs:
        raise ValueError("Unexpected requests remain in the curated target")
    for name in ("experiments", "eval_results", "experiment_notes", "rag_work", "rag_work_outputs",
                 "work_traces", "lab_runs", "rag_mcp_snapshots", "jobs"):
        if counts[name]:
            raise ValueError(f"Excluded data remains in {name}")
    app = FastAPI()
    for router in (runs.router, indexes.router, artifacts.router):
        app.include_router(router, prefix="/api")
    # Only this in-process verifier uses the dependency override; production auth is unchanged.
    app.dependency_overrides[current_owner] = lambda: "migration-verifier"
    verified_runs, verified_traces = 0, set()
    with TestClient(app) as client:
        listing = client.get("/api/runs?limit=500")
        assert listing.status_code == 200 and len(listing.json()) == expected_runs
        for row in plan.rows[Run]:
            response = client.get(f"/api/runs/{row['run_id']}")
            assert response.status_code == 200
            saved = response.json()["result"]
            assert saved["question"] == row["question"] and saved["final_answer"]
            assert saved["generation"]["provider"] != "mock"
            trace = client.get(f"/api/traces/{row['trace_id']}")
            assert trace.status_code == 200 and trace.json()
            assert all(stage["status"] != "running" for stage in trace.json())
            verified_traces.add(row["trace_id"])
            verified_runs += 1
        for version in {row["index_version"] for row in plan.rows[Run]}:
            index = load_index(version)
            matrix = index.vectors()
            assert matrix.ndim == 2 and np.isfinite(matrix).all()
            metadata = next(row for row in plan.rows[IndexVersionRecord] if row["index_version"] == version)
            assert matrix.shape == (metadata["chunk_count"], metadata["embedding_dim"])
            assert vector_preview(version, 0, 1)["rows"]
            for row in plan.rows[Run]:
                result = read_json(row["result_path"])
                assert all(hit["chunk_id"] in index.by_id for hit in result["retrieval"])
            if restore_vectors:
                ensure_vector_index(version)
    for record in plan.rows[Artifact]:
        assert read_bytes(record["path"]) == record["payload"], record["path"]

    source_cipher = Fernet((plan.source / ".work-job-key").read_bytes())
    for row in plan.rows[PersonalOpenAIKey]:
        plain = source_cipher.decrypt(row["credential"].encode()).decode()
        owner, _, key = plain.partition("\0")
        assert owner == row["subject"] and personal_openai.read(owner) == key
    grading = plan.source / ".lab.sqlite3.grading-openai-key"
    if grading.exists():
        assert grading_openai_key() == source_cipher.decrypt(grading.read_bytes()).decode()
    for row in plan.rows[ApiKey]:
        saved = db.row(select(ApiKey).where(ApiKey.owner == row["owner"]))
        assert saved and all(saved[key] == row[key] for key in ("digest", "fingerprint", "expires_at", "hosted_domain"))
    return {"status": "passed", "counts": counts, "requests_verified_through_api": verified_runs,
            "request_traces_verified": len(verified_traces), "artifact_bytes_verified": len(plan.rows[Artifact]),
            "personal_keys_verified": len(plan.rows[PersonalOpenAIKey]), "grading_key_verified": grading.exists(),
            "vectors_restored": restore_vectors, "database": str(get_settings().db_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-backup", required=True, type=Path)
    parser.add_argument("--submission-id", required=True)
    parser.add_argument("--expected-runs", required=True, type=int)
    parser.add_argument("--restore-vectors", action="store_true")
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    result = verify(args.source_backup, args.submission_id, args.expected_runs, restore_vectors=args.restore_vectors)
    args.report.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
