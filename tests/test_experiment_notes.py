"""사람이 쓰는 실험 결과 기록: 저장·재조회·동시 수정·실행 전 기록 잠금·근거 검증·A/B 비교."""
import json

import pytest
from fastapi.testclient import TestClient

from app.experiments.runner import create_experiment, experiment_results, get_experiment, run_experiment
from app.storage import db
from tests.conftest import set_method

CASES = [{"question_id": "s1", "question": "MFC-B200DW 용지 걸림", "gold_source_file": "sample_manual.pdf",
          "gold_pdf_pages": [2], "origin": "smoke"},
         {"question_id": "s2", "question": "TS-05 오류", "gold_source_file": "sample_manual.pdf",
          "gold_pdf_pages": [3], "origin": "smoke"}]


@pytest.fixture()
def client(lab_env):
    from app.api.main import app

    (lab_env / "data" / "eval" / "smoke.jsonl").write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in CASES), encoding="utf-8")
    return TestClient(app)


def _create_response(client, test_cfg, **extra):
    body = {"name": "dense 기준", "owner": "alice", "dataset": "smoke", "config": test_cfg.model_dump(),
            "hypothesis": "dense 만으로 Hit@5 가 충분하다", "purpose": "기준선", "enqueue": False, **extra}
    return client.post("/api/experiments", json=body)


def _create(client, test_cfg, **extra):
    response = _create_response(client, test_cfg, **extra)
    assert response.status_code == 200, response.text
    return response.json()["experiment_id"]


def _put(client, exp_id, **body):
    return client.put(f"/api/experiments/{exp_id}/note", json={"author": "alice", **body})


def _auto_snapshot(exp_id):
    conn = db.get_conn()
    exp = dict(conn.execute("SELECT * FROM experiments WHERE experiment_id=?", (exp_id,)).fetchone())
    evals = [tuple(r) for r in conn.execute("SELECT * FROM eval_results WHERE experiment_id=? ORDER BY rowid", (exp_id,))]
    runs = [tuple(r) for r in conn.execute("SELECT * FROM runs WHERE experiment_id=? ORDER BY run_id", (exp_id,))]
    return exp, evals, runs


def _creation_counts():
    conn = db.get_conn()
    return tuple(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                 for table in ("experiments", "experiment_notes", "experiment_note_revisions", "jobs"))


@pytest.mark.parametrize("field", ["expected_result", "falsification_criteria"])
def test_invalid_pre_run_note_leaves_no_experiment_or_job(client, test_cfg, field):
    before = _creation_counts()
    for _ in range(2):
        response = _create_response(client, test_cfg, enqueue=True, **{field: "가" * 20_001})
        assert response.status_code == 422, response.text
        assert response.json()["detail"][0]["loc"] == ["body", field]
    assert _creation_counts() == before


def test_create_experiment_commits_pre_run_note_and_job(client, test_cfg):
    before = _creation_counts()
    expected_result = "가" * 20_000
    response = _create_response(client, test_cfg, expected_result=expected_result, enqueue=True)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["job_id"]
    created = client.get(f"/api/experiments/{result['experiment_id']}/note").json()
    assert created["experiment"]["status"] == "queued"
    assert created["note"]["pre_recorded_status"] == "created"
    assert created["note"]["content"]["expected_result"] == expected_result
    assert _creation_counts() == tuple(count + 1 for count in before)


def test_queue_failure_rolls_back_experiment_and_pre_run_note(client, test_cfg, monkeypatch):
    from app.experiments import runner

    before = _creation_counts()
    queue_experiment = runner.queue_experiment

    def interrupt_after_queue(exp_id, owner):
        queue_experiment(exp_id, owner)
        raise RuntimeError("queue write interrupted")

    monkeypatch.setattr(runner, "queue_experiment", interrupt_after_queue)
    response = _create_response(client, test_cfg, expected_result="실행 전 예상", enqueue=True)
    assert response.status_code == 422 and response.json()["detail"] == "queue write interrupted"
    assert _creation_counts() == before


def test_note_is_saved_reloaded_and_pre_run_thoughts_are_locked(client, test_cfg):
    exp_id = _create(client, test_cfg, expected_result="Hit@5 0.5 이상", falsification_criteria="Hit@5 < 0.3")
    before = client.get(f"/api/experiments/{exp_id}/note").json()
    assert before["note"]["revision"] == 1 and before["note"]["pre_recorded_status"] == "created"
    assert before["context"]["run_count"] == 0 and not before["context"]["has_metrics"]
    assert not before["context"]["pre_locked"] and before["context"]["hypothesis_source"] == "experiment"

    summary = run_experiment(exp_id)
    auto = _auto_snapshot(exp_id)
    row = experiment_results(exp_id)[0]
    loaded = client.get(f"/api/experiments/{exp_id}/note").json()
    assert loaded["context"]["pre_locked"] and loaded["context"]["run_count"] == 2
    assert loaded["context"]["has_metrics"] and not loaded["context"]["stale"]  # 실행 전 기록은 '재실행됨'이 아니다

    content = {**loaded["note"]["content"], "observed_result": "s2 는 10위 밖", "unexpected": "TS-05 가 BM25 에 유리",
               "verdict": "partial", "decision": "hold", "decision_rationale": "BM25 비교 필요", "revalidate": True,
               "causes": [{"code": "F-RETR", "status": "suspected", "detail": "오류 코드 토큰"},
                          {"code": "F-CHUNK", "status": "verified", "detail": "Trace 의 청크에서 코드가 잘려 있음"}],
               "evidence": [{"kind": "run", "ref": row["run_id"]}, {"kind": "trace", "ref": row["trace_id"]},
                            {"kind": "metric", "ref": "hit@5", "value": 0.99}]}
    saved = _put(client, exp_id, base_revision=1, request_id="req-1", **content)
    assert saved.status_code == 200, saved.text
    note = saved.json()["note"]
    assert note["revision"] == 2 and note["updated_by"] == "alice"
    metric = note["content"]["evidence"][2]
    assert metric["value"] == summary["hit@5"]  # 보낸 값이 아니라 실험 요약의 값
    assert note["content"]["evidence"][0]["trace_id"] == row["trace_id"]
    assert not client.get(f"/api/experiments/{exp_id}/note").json()["context"]["stale"]

    # 새로 불러와도 그대로 (새로고침·화면 이동 후 재조회)
    again = client.get(f"/api/experiments/{exp_id}/note").json()["note"]
    assert again["content"] == note["content"] and again["updated_at"] == note["updated_at"]

    # 실행 전 기록과 실험 가설은 바꿀 수 없다
    locked = _put(client, exp_id, base_revision=2, **{**note["content"], "expected_result": "사후에 바꾼 예상"})
    assert locked.status_code == 422 and "실행 전" in locked.json()["detail"]
    hyp = _put(client, exp_id, base_revision=2, **{**note["content"], "hypothesis": "다른 가설"})
    assert hyp.status_code == 422
    assert get_experiment(exp_id)["hypothesis"] == "dense 만으로 Hit@5 가 충분하다"

    # 자동 실행 기록은 손대지 않는다
    assert _auto_snapshot(exp_id) == auto

    revs = client.get(f"/api/experiments/{exp_id}/note/revisions").json()
    assert [r["revision"] for r in revs] == [2, 1]
    assert revs[1]["content"]["expected_result"] == "Hit@5 0.5 이상"
    assert client.get("/api/experiment-notes").json()[0] == {
        "experiment_id": exp_id, "revision": 2, "updated_at": note["updated_at"], "updated_by": "alice",
        "verdict": "partial", "decision": "hold"}


def test_repeated_saves_and_concurrent_edits(client, test_cfg):
    exp_id = _create(client, test_cfg)
    first = _put(client, exp_id, base_revision=0, request_id="click-1", observed_result="A")
    assert first.status_code == 200 and first.json()["note"]["revision"] == 1
    # 같은 요청을 다시 보냄 (연속 클릭·응답 유실 후 재시도) → 한 번만 반영
    replay = _put(client, exp_id, base_revision=0, request_id="click-1", observed_result="A")
    assert replay.status_code == 200 and replay.json()["note"]["revision"] == 1
    # 새 요청이지만 오래된 revision → 충돌
    stale_new = _put(client, exp_id, base_revision=0, request_id="click-2", observed_result="A2")
    assert stale_new.status_code == 409

    # 두 사람이 revision 1 을 보고 고침: 먼저 저장한 쪽만 반영, 뒤는 409 + 서버 내용
    bob = _put(client, exp_id, base_revision=1, request_id="bob", author="bob", observed_result="B")
    carol = _put(client, exp_id, base_revision=1, request_id="carol", author="carol", observed_result="C")
    assert bob.status_code == 200 and carol.status_code == 409
    detail = carol.json()["detail"]
    assert detail["current"]["revision"] == 2 and detail["current"]["content"]["observed_result"] == "B"
    assert detail["current"]["updated_by"] == "bob" and "last_request_id" not in detail["current"]
    # 충돌을 확인한 뒤 최신 revision 으로 다시 저장하면 반영되고, 이전 내용은 기록에 남는다
    retry = _put(client, exp_id, base_revision=2, request_id="carol-2", author="carol", observed_result="C")
    assert retry.json()["note"]["revision"] == 3
    history = [r["content"]["observed_result"] for r in client.get(f"/api/experiments/{exp_id}/note/revisions").json()]
    assert history == ["C", "B", "A"]


def test_missing_experiment_and_input_validation(client, test_cfg):
    assert client.get("/api/experiments/exp_missing/note").status_code == 404
    assert _put(client, "exp_missing", observed_result="x").status_code == 404
    assert client.get("/api/experiments/exp_missing/note/revisions").status_code == 404
    exp_id = _create(client, test_cfg, hypothesis="")
    assert client.get(f"/api/experiments/{exp_id}/compare/exp_missing").status_code == 404
    assert client.get(f"/api/experiments/{exp_id}/compare/{exp_id}").status_code == 422

    bad = [
        {"causes": [{"code": "F-RETR", "status": "verified"}]},             # 확인됐다면서 근거 없음
        {"causes": [{"code": "F-OTHER"}]},                                   # 기타는 직접 서술
        {"causes": [{"code": "E-OFFICIAL"}]},                                # 없는 코드
        {"verdict": "great"}, {"decision": "maybe"},
        {"unknown_field": "x"},
        {"observed_result": "가" * 20_001},
        {"evidence": [{"kind": "run", "ref": "run_other"}]},                 # 이 실험의 실행이 아님
        {"evidence": [{"kind": "metric", "ref": "hit@5"}]},                  # 아직 지표가 없음
        {"evidence": [{"kind": "other"}]},
        {"next_experiment_id": exp_id}, {"next_experiment_id": "exp_missing"},
        {"base_revision": -1},
    ]
    for body in bad:
        response = _put(client, exp_id, **body)
        assert response.status_code == 422, (body, response.text)
    assert _put(client, exp_id, author="  ").status_code == 422             # 작성자 없음
    assert client.get(f"/api/experiments/{exp_id}/note").json()["note"] is None  # 실패한 저장은 남지 않는다

    # 가설 없이 만든 실험은 기록에 가설을 보탤 수 있다 (실행 전이라 그 상태가 같이 남는다)
    ok = _put(client, exp_id, hypothesis="보탠 가설", causes=[{"code": "F-OTHER", "detail": "PDF 표 누락"}])
    assert ok.status_code == 200, ok.text
    assert ok.json()["note"]["pre_recorded_status"] == "created"
    assert ok.json()["context"]["hypothesis_source"] == "note"


def test_failed_run_without_metrics_can_still_be_recorded(client, test_cfg, lab_env):
    exp_id = _create(client, test_cfg)
    with open(lab_env / "data" / "eval" / "smoke.jsonl", "a", encoding="utf-8") as f:
        f.write('\n{"question_id": "s3", "question": "q"}')
    with pytest.raises(RuntimeError):
        run_experiment(exp_id)
    data = client.get(f"/api/experiments/{exp_id}/note").json()
    assert data["experiment"]["status"] == "failed" and data["experiment"]["error"]
    assert data["context"]["run_count"] == 0 and not data["context"]["has_metrics"]
    assert _put(client, exp_id, evidence=[{"kind": "metric", "ref": "hit@5"}]).status_code == 422
    saved = _put(client, exp_id, verdict="failure", causes=[{"code": "F-EVAL", "status": "verified",
                                                            "detail": "실험 생성 후 평가셋이 바뀜 (실행 오류 문장)"}])
    assert saved.status_code == 200 and saved.json()["note"]["content"]["causes"][0]["code"] == "F-EVAL"


def test_comparison_shows_condition_differences_and_both_notes(client, test_cfg, lab_env):
    a = _create(client, test_cfg)
    run_experiment(a)
    (lab_env / "data" / "eval" / "other.jsonl").write_text(json.dumps(CASES[0], ensure_ascii=False), encoding="utf-8")
    b = _create(client, set_method(test_cfg.model_copy(deep=True), "bm25"), name="bm25", dataset="other",
                parent_experiment_id=a)
    _put(client, a, base_revision=0, decision="reject", next_experiment_id=b, next_plan="BM25 로 비교")
    result = client.get(f"/api/experiments/{a}/compare/{b}")
    assert result.status_code == 200, result.text
    data = result.json()
    areas = {d["area"] for d in data["differences"]}
    assert {"dataset", "retrieval", "index"} <= areas and not data["same_dataset"]
    assert data["a"]["note"]["content"]["decision"] == "reject" and data["b"]["note"] is None
    assert "config_yaml" not in data["a"]["experiment"]
    assert data["b"]["context"]["run_count"] == 0


def test_old_database_gets_note_tables_without_touching_experiments(lab_env, test_cfg):
    from app.config import get_settings

    (lab_env / "data" / "eval" / "smoke.jsonl").write_text(json.dumps(CASES[0], ensure_ascii=False), encoding="utf-8")
    exp_id = create_experiment("old", "a", test_cfg, "smoke", hypothesis="예전 가설")
    conn = db.get_conn()
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.execute("DROP TABLE experiment_notes")
    conn.execute("DROP TABLE experiment_note_revisions")
    conn.close()
    db._local.conn = None
    reopened = db.connect(get_settings().db_path)
    tables = {r[0] for r in reopened.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"experiment_notes", "experiment_note_revisions"} <= tables
    assert reopened.execute("PRAGMA user_version").fetchone()[0] == version
    assert reopened.execute("SELECT hypothesis FROM experiments WHERE experiment_id=?", (exp_id,)).fetchone()[0] == "예전 가설"
    reopened.close()


def test_note_api_requires_the_google_session(monkeypatch):
    from app.api.auth import CALLBACK_PATH, GoogleAuth
    from app.api.main import app

    origin = "https://lab.example.test"
    settings = GoogleAuth("test-client", "test-secret", "s" * 48, origin + CALLBACK_PATH,
                          origin, frozenset({"member@example.test"}), frozenset())
    monkeypatch.setattr(app.state, "google_auth", settings, raising=False)
    client = TestClient(app)
    assert client.get("/api/experiments/exp_x/note").status_code == 401
    assert client.put("/api/experiments/exp_x/note", json={}).status_code == 401
    assert client.get("/api/experiment-notes").status_code == 401
