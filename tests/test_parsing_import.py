"""CLI 파싱 실험 결과 → 웹 Lab 실험 목록 가져오기 회귀 테스트."""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.experiments.parsing_import import normalize
from app.storage import db
from app.storage.models import Experiment, Run


def example():
    return {
        "fixed_conditions": {
            "parsers": {"A": "pymupdf", "D": "layout"},
            "pdfs": {"sample.pdf": {"pages": 15}},
        },
        "results": {
            "p1_gold_24pages_89cases": {
                "전체": {"cases": 10, "A_pymupdf": {"pass": 6, "partial": 2, "mix": 2},
                         "D_layout": {"pass": 9, "partial": 0, "mix": 1}},
                "표": {"cases": 5, "A_pymupdf": {"pass": 2, "partial": 2, "mix": 1},
                     "D_layout": {"pass": 4, "partial": 0, "mix": 1}},
            },
            "p2_retrieval_22q": {
                "D_layout": {"model_filter": {"hit@5": 0.8, "mrr@5": 0.7}},
            },
        },
    }


def test_import_keeps_actual_measurements_and_no_fake_runs(lab_env):
    from app.api.main import app

    client = TestClient(app)
    payload = {"metrics": example(), "source": "old-results/metrics.json"}
    response = client.post("/api/experiments/import-parsing", json=payload)
    assert response.status_code == 200, response.text
    ids = response.json()["created"]
    assert len(ids) == 2
    assert db.scalar(select(func.count()).select_from(Run)) == 0
    items = client.get("/api/experiments").json()
    assert {row["experiment_id"] for row in items} == set(ids)
    a = next(item for item in items if item["notes"]["imported_benchmark"]["parser"] == "pymupdf")
    d = next(item for item in items if item["notes"]["imported_benchmark"]["parser"] == "layout")
    assert a["summary"]["parsing_pass"] == 6
    assert a["summary"]["parsing_mix"] == 2
    assert "hit@5" not in a["summary"]  # not measured
    assert d["summary"]["parsing_pass"] == 9
    assert d["summary"]["hit@5"] == 0.8
    assert d["notes"]["imported_benchmark"]["gold_review"] == "사람 독립 검수 필요"
    assert client.get("/api/overview").json()["experiments"] == 2
    assert client.get("/api/overview").json()["runs"] == 0

    again = client.post("/api/experiments/import-parsing", json=payload)
    assert again.status_code == 200
    assert again.json()["created"] == []
    assert set(again.json()["existing"]) == set(ids)
    assert db.scalar(select(func.count()).select_from(Experiment)) == 2


def test_invalid_metrics_rejected_without_db_writes(lab_env):
    from app.api.main import app

    client = TestClient(app)
    invalid = example()
    invalid["results"]["p1_gold_24pages_89cases"]["전체"]["A_pymupdf"]["pass"] = 999
    result = client.post("/api/experiments/import-parsing", json={"metrics": invalid})
    assert result.status_code == 422
    assert db.scalar(select(func.count()).select_from(Experiment)) == 0


def test_normalize_preserves_per_category_counts():
    rows = normalize(example())
    assert rows[1]["kinds"]["표"]["cases"] == 5
    assert rows[1]["ms_per_page"] is None
