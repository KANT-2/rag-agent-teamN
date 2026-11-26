"""새 실험: 평가셋 → 기준 A(팀 기본·기존 실험, 기존 데이터) → 한 단계만 바꾼 B."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.conftest import save_version, write_dataset

PLAN = "/api/experiments/plan"
CASES = [{"question_id": "q1", "question": "TS-05 오류가 나면?", "gold_pdf_pages": [3]},
         {"question_id": "q2", "question": "토너 교체 방법은?", "gold_pdf_pages": [2]}]


@pytest.fixture()
def client(lab_env, test_cfg, monkeypatch):
    from app.api.main import app
    from app.experiments import plans

    monkeypatch.setattr(plans, "baseline_config", lambda: test_cfg)
    write_dataset(lab_env, CASES)
    return TestClient(app)


def _saved_embedding(client, test_cfg, *, size: int | None = None, dim: int = 16) -> dict:
    chunking = test_cfg.chunking.model_dump()
    if size:
        chunking["levels"][0]["steps"][-1]["params"].update(size=size, overlap=10)
    parsed = save_version(client, "pdf", filename="sample_manual.pdf",
                          parse={"op": "pymupdf", "params": {"extract_images": False}})
    chunks = save_version(client, "chunking", source=parsed, chunking=chunking)
    return save_version(client, "embedding", source=chunks, embed={"op": "hash", "params": {"dim": dim}})


def _setting(client, stage: str, name: str, config: dict) -> str:
    reply = client.post("/api/stage-settings", json={"stage": stage, "name": name, "config": config})
    assert reply.status_code == 200, reply.text
    return reply.json()["setting_id"]


def _post(client, path: str, body: dict, status: int = 200) -> dict:
    reply = client.post(path, json=body)
    assert reply.status_code == status, reply.text
    return reply.json()


def _ref(saved: dict) -> dict:
    return {"kind": saved["kind"], "record_id": saved["record_id"]}


def test_saved_data_runs_without_recomputing_and_b_changes_one_stage(client, test_cfg, monkeypatch):
    from app.pipeline import offline
    from app.workers.worker import main as work

    embedded = _saved_embedding(client, test_cfg)
    bm25 = _setting(client, "retrieval", "BM25", {"method": "bm25", "top_k": 3})
    plan = {"dataset": "smoke", "data": {"sources": [_ref(embedded)]},
            "change": {"stage": "retrieval", "value": bm25},
            "hypothesis": "BM25가 오류 코드 질문에 더 맞다", "expected_result": "B의 Hit@5가 높다",
            "falsification_criteria": "B의 Hit@5가 A보다 낮으면 기각"}

    shown = _post(client, f"{PLAN}/preview", plan)
    assert shown["questions"] == 2 and shown["a"]["reuse"] is None
    assert shown["a"]["data"]["kind"] == shown["b"]["data"]["kind"] == "sources"
    assert shown["a"]["data"]["documents"] == ["sample_manual.pdf"]
    assert shown["b"]["stages"] == ["retrieval"]

    def unexpected(*args, **kwargs):
        pytest.fail("기존 데이터로 실행하는 실험은 파싱·임베딩을 다시 하지 않아야 합니다.")

    monkeypatch.setattr(offline, "parse_pdf_cached", unexpected)
    monkeypatch.setattr(offline, "embed_index", unexpected)
    created = _post(client, PLAN, plan)
    assert len(created["experiments"]) == len(created["job_ids"]) == 2 and created["reused"] is None
    work(once=True)
    a, b = [client.get(f"/api/experiments/{exp_id}").json()["experiment"] for exp_id in created["experiments"]]
    assert a["status"] == b["status"] == "done", (a["error"], b["error"])
    assert a["index_version"] == b["index_version"]
    assert a["dataset_name"] == b["dataset_name"] == "smoke" and "hit@5" in b["summary"]
    assert b["parent_experiment_id"] == a["experiment_id"]
    assert set(b["changed_fields"]) and all(path.startswith(("retrieval", "post")) for path in b["changed_fields"])
    assert a["notes"]["comparison"]["peer"] == b["experiment_id"] and b["notes"]["comparison"]["position"] == 1
    assert a["notes"]["data"] == {"sources": [_ref(embedded)]}
    note = client.get(f"/api/experiments/{b['experiment_id']}/note").json()["note"]["content"]
    assert note["expected_result"] == "B의 Hit@5가 높다"

    # 끝난 실험을 기준으로 고르면 A 를 다시 실행하지 않고 B 만 만든다. B 는 A 와 같은 인덱스에서 검색한다.
    top2 = _setting(client, "retrieval", "BM25 2개", {"method": "bm25", "top_k": 2})
    again = _post(client, PLAN, {"dataset": "smoke", "base_experiment": b["experiment_id"],
                                 "change": {"stage": "retrieval", "value": top2}})
    assert again["reused"] == b["experiment_id"] and len(again["created"]) == len(again["job_ids"]) == 1
    work(once=True)
    c = client.get(f"/api/experiments/{again['created'][0]}").json()["experiment"]
    assert c["status"] == "done" and c["index_version"] == b["index_version"]
    assert c["parent_experiment_id"] == b["experiment_id"]


def test_b_must_change_exactly_one_thing(client, test_cfg):
    embedded = _saved_embedding(client, test_cfg)
    other = _saved_embedding(client, test_cfg, size=120, dim=32)  # 청킹·임베딩 두 단계가 다르다
    same_dim = _saved_embedding(client, test_cfg, dim=32)          # 임베딩만 다르다
    base = {"dataset": "smoke", "data": {"sources": [_ref(embedded)]}}

    two = _post(client, f"{PLAN}/preview", {**base, "change": {"stage": "data", "data": {"sources": [_ref(other)]}}}, 422)
    assert "한 단계만" in two["detail"]
    one = _post(client, f"{PLAN}/preview", {**base, "change": {"stage": "data", "data": {"sources": [_ref(same_dim)]}}})
    assert one["b"]["stages"] == ["embed"] and one["b"]["data"]["kind"] == "sources"

    same = _setting(client, "chunking", "기준 청킹", test_cfg.chunking.model_dump())
    unchanged = _post(client, f"{PLAN}/preview", {**base, "change": {"stage": "chunking", "value": same}}, 422)
    assert "A와 같습니다" in unchanged["detail"]

    chunking = test_cfg.chunking.model_dump()
    chunking["levels"][0]["steps"][-1]["params"].update(size=110, overlap=10)
    shorter = _setting(client, "chunking", "짧은 청킹", chunking)
    rebuilt = _post(client, f"{PLAN}/preview", {**base, "change": {"stage": "chunking", "value": shorter}})
    assert rebuilt["b"]["stages"] == ["chunking"] and rebuilt["b"]["data"] == {"kind": "build"}
    assert any("새로 합니다" in note for note in rebuilt["notes"])


def test_plan_inputs_are_checked_before_anything_is_created(client, test_cfg, lab_env):
    embedded = _saved_embedding(client, test_cfg)
    both = _post(client, f"{PLAN}/preview", {"dataset": "smoke", "questions": ["토너?"]}, 422)
    assert "평가셋" in str(both["detail"])
    mixed = _post(client, f"{PLAN}/preview", {"dataset": "smoke", "base_experiment": "exp_x",
                                              "data": {"sources": [_ref(embedded)]}}, 422)
    assert "기존 실험" in str(mixed["detail"])
    write_dataset(lab_env, [{"question_id": "q1", "question": "다른 문서", "gold_pdf_pages": [1],
                             "gold_source_file": "other_manual.pdf"}], name="other")
    missing = _post(client, f"{PLAN}/preview", {"dataset": "other", "data": {"sources": [_ref(embedded)]}}, 422)
    assert "other_manual.pdf" in missing["detail"]
    assert client.get("/api/experiments").json() == []


def test_single_run_from_team_default_with_typed_questions(client):
    from app.workers.worker import main as work

    created = _post(client, PLAN, {"questions": ["토너 교체 방법은?"], "name": "기본 확인"})
    assert len(created["experiments"]) == 1
    work(once=True)
    exp = client.get(f"/api/experiments/{created['experiments'][0]}").json()["experiment"]
    assert exp["status"] == "done" and exp["name"] == "기본 확인" and exp["dataset_name"] == "직접 입력"
    assert "comparison" not in exp["notes"] and "data" not in exp["notes"]


def test_rerunning_an_experiment_reuses_its_data_but_runs_again(client):
    from app.workers.worker import main as work

    first = _post(client, PLAN, {"dataset": "smoke"})["experiments"][0]
    work(once=True)
    done = client.get(f"/api/experiments/{first}").json()["experiment"]
    again = _post(client, PLAN, {"dataset": "smoke", "base_experiment": first})
    assert again["reused"] is None and len(again["created"]) == 1
    work(once=True)
    rerun = client.get(f"/api/experiments/{again['created'][0]}").json()["experiment"]
    assert rerun["status"] == "done" and rerun["index_version"] == done["index_version"]
    assert rerun["notes"]["data"] == {"index_version": done["index_version"]}
    assert rerun["parent_experiment_id"] == first and rerun["pipeline_config_hash"] == done["pipeline_config_hash"]


def test_a_and_b_retain_selected_stage_version_references(client, test_cfg):
    embedded = _saved_embedding(client, test_cfg)
    versions = {stage: client.get(f"/api/data/versions/{path}").json()["records"][0]
                for stage, path in (("parse", "pdf"), ("chunking", "chunking"), ("embed", "embedding"))}
    source = _ref(versions["parse"])
    chunking = test_cfg.chunking.model_dump()
    chunking["levels"][0]["steps"][-1]["params"]["size"] = 110
    changed = save_version(client, "chunking", source=source, chunking=chunking)
    plan = {"dataset": "smoke", "a": {stage: _ref(row) for stage, row in versions.items()},
            "change": {"stage": "chunking", "value": _ref(changed)}, "hypothesis": "크기 하나를 줄여 비교한다"}
    preview = _post(client, f"{PLAN}/preview", plan)
    assert len(preview["b"]["changes"]) == 1
    created = _post(client, PLAN, plan)
    a, b = [client.get(f"/api/experiments/{exp_id}").json()["experiment"] for exp_id in created["experiments"]]
    assert a["notes"]["stage_sources"]["embed"]["record_id"] == embedded["record_id"]
    assert a["notes"]["stage_sources"]["chunking"]["record_id"] == versions["chunking"]["record_id"]
    assert b["notes"]["stage_sources"]["chunking"]["record_id"] == changed["record_id"]
    assert b["parent_experiment_id"] == a["experiment_id"] and len(b["changed_fields"]) == 1


def _completed_work(client, test_cfg, monkeypatch):
    from app.experiments.workbench import records

    monkeypatch.setattr(records, "baseline_config", lambda: test_cfg)
    work = _post(client, "/api/rag-work", {"source_file": "sample_manual.pdf", "name": "저장한 작업"})
    for stage in ("parse", "chunking", "embed"):
        config = client.get(f"/api/rag-work/{work['work_id']}/steps/{stage}/config").json()["config"]
        work = _post(client, f"/api/rag-work/{work['work_id']}/steps/{stage}", {
            "revision": work["revision"], "config": config,
        })["work"]
    return work


def test_team_work_results_are_pinned_and_reused_without_recomputing(client, test_cfg, monkeypatch, as_owner):
    import numpy as np
    from app.config import PipelineConfig
    from app.pipeline import offline
    from app.pipeline.index_store import load_index
    from app.workers.worker import main as run_worker

    with as_owner("alice"):
        work = _completed_work(client, test_cfg, monkeypatch)
    root = f"/api/rag-work/{work['work_id']}"
    result = client.get(f"{root}/steps/embed").json()["result"]
    source = {"kind": "work", "record_id": result["attempt_id"]}
    original = load_index(result["summary"]["index_version"])
    expected = {chunk.chunk_id: original.vectors()[chunk.vector_row].copy() for chunk in original.units}

    def unexpected(*args, **kwargs):
        pytest.fail("단계별 작업의 저장된 결과를 다시 계산했습니다.")

    monkeypatch.setattr(offline, "parse_document", unexpected)
    monkeypatch.setattr(offline, "chunk_document", unexpected)
    monkeypatch.setattr(offline, "embed_index", unexpected)
    plan = {"dataset": "smoke", "base_work": work["work_id"],
            "change": {"stage": "dense", "patch": {"top_k": 3}}}
    with as_owner("bob"):
        assert work["work_id"] in {row["work_id"] for row in client.get("/api/rag-work?search=저장한 작업").json()}
        shown = _post(client, f"{PLAN}/preview", plan)
        assert shown["a"]["data"] == shown["b"]["data"] == {
            "kind": "sources", "documents": ["sample_manual.pdf"], "sources": [source]}
        created = _post(client, PLAN, plan)
        assert len(client.get("/api/rag-work").json()) == 1  # 비교용 작업을 복제하지 않는다
        assert client.get(root).json()["revision"] == work["revision"]

    # 생성 뒤 원 작업의 설정이 바뀌어도 실험은 생성 시점의 결과를 계속 쓴다.
    with as_owner("alice"):
        config = test_cfg.chunking.model_dump()
        config["levels"][-1]["steps"][-1]["params"]["size"] = 110
        changed = client.put(f"{root}/steps/chunking/config", json={"revision": work["revision"], "config": config})
        assert changed.is_success, changed.text
        assert "embed" not in changed.json()["completed"]
    run_worker(once=True)
    a, b = [client.get(f"/api/experiments/{exp_id}").json()["experiment"] for exp_id in created["experiments"]]
    assert a["status"] == b["status"] == "done", (a["error"], b["error"])
    assert a["index_version"] == b["index_version"]
    for exp in (a, b):
        assert exp["notes"]["base_work"] == work["work_id"]
        assert exp["notes"]["data"] == {"sources": [source]}
        assert exp["notes"]["data_owner"] == "bob"
        assert PipelineConfig.from_yaml_str(exp["config_yaml"]).chunking == test_cfg.chunking
    shared = load_index(a["index_version"])
    for chunk in shared.units:
        np.testing.assert_array_equal(shared.vectors()[chunk.vector_row], expected[chunk.chunk_id])


def test_work_data_rejects_stale_pdfs_and_missing_evaluation_documents(client, test_cfg, monkeypatch, lab_env):
    work = _completed_work(client, test_cfg, monkeypatch)
    write_dataset(lab_env, [{"question_id": "missing", "question": "다른 문서", "gold_pdf_pages": [1],
                             "gold_source_file": "other_manual.pdf"}], name="other")
    missing = _post(client, f"{PLAN}/preview", {"dataset": "other", "base_work": work["work_id"]}, 422)
    assert "other_manual.pdf" in missing["detail"]
    with (lab_env / "data/pdfs/sample_manual.pdf").open("ab") as stream:
        stream.write(b"\nchanged PDF")
    stale = _post(client, PLAN, {"dataset": "smoke", "base_work": work["work_id"]}, 422)
    assert "원본 PDF" in stale["detail"]
    assert client.get("/api/experiments").json() == []


def test_work_data_is_kept_for_a_when_b_changes_an_offline_stage(client, test_cfg, monkeypatch):
    work = _completed_work(client, test_cfg, monkeypatch)
    shown = _post(client, f"{PLAN}/preview", {"dataset": "smoke", "base_work": work["work_id"],
                  "change": {"stage": "chunking", "value": "builtin:chunk400"}})
    assert shown["a"]["data"]["kind"] == "sources"
    assert shown["b"]["data"] == {"kind": "build"}
    assert shown["b"]["stages"] == ["chunking"]
