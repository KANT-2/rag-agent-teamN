import pytest
from sqlalchemy.exc import NoResultFound
from app.experiments.home_question import ask


def test_home_question_uses_selected_index_and_persists_manual_run(lab_env, test_cfg, set_env):
    from app.pipeline.offline import build_index
    from app.storage import run_records
    set_env(OPENAI_API_KEY="")
    iv = build_index(test_cfg).index_version
    result = ask("용지 걸림", iv, "alice", None)
    assert not result.get("error")
    assert result["retrieval"] and result["index_version"] == iv
    assert "generation" not in result
    rows, count = run_records.list_runs("alice", limit=5, offset=0, experiment_id=None,
                                      source="manual", search="", status="ok")
    assert count == 1 and rows[0]["trace_id"] == result["trace_id"]
    with pytest.raises(NoResultFound):
        ask("질문", "missing", "alice", None)


def test_home_uses_active_submission_and_keeps_private_indexes_scoped(lab_env, test_cfg, set_env):
    from sqlalchemy import update
    from app.experiments.home_overview import overview
    from app.experiments.workbench import records
    from app.pipeline.offline import build_index
    from app.pipeline.online import run_query
    from app.schemas.models import utcnow
    from app.storage import db, run_records
    from app.storage.models import AgentSubmission, IndexVersionRecord
    set_env(OPENAI_API_KEY="")
    work = records.create(records.WorkRequest(source_file="sample_manual.pdf"), "bob")
    private = build_index(test_cfg, created_by="bob", work_id=work["work_id"]).index_version
    with pytest.raises(NoResultFound):
        ask("용지 걸림", private, "alice", None)
    now = utcnow().isoformat()
    db.add(IndexVersionRecord(index_version="shared_latest", created_at=now, dataset_version="d", status="ready",
                             pipeline=test_cfg.index_part()))
    db.add(AgentSubmission(submission_id="active", work_id=work["work_id"], work_name="활성 제출",
        revision=0, index_version=private, commit_sha="a" * 40, config_hash=test_cfg.config_hash(),
        config=test_cfg.model_dump(), endpoint="https://example.test", activated_at=now, activated_by="bob"))
    assert overview("alice")["route"]["index_version"] == private
    result = ask("용지 걸림", private, "alice", None)
    assert not result.get("error") and run_records.trace_is_visible(result["trace_id"], "alice")
    run_query("공식 질문", test_cfg, private, created_by="submission:active", shared_submission=True, generate=False)
    assert overview("alice")["arrival_counts"] == {"manual": 1, "submission": 1}
    db.execute(update(AgentSubmission).where(AgentSubmission.submission_id == "active").values(finished_at=now))
    data = overview("alice")
    assert data["route"]["index_version"] == "shared_latest" and data["submission"]["finished_at"] == now
    with pytest.raises(NoResultFound):
        ask("용지 걸림", private, "alice", None)


def test_today_arrivals_do_not_label_historical_answers_as_today(lab_env, test_cfg, set_env):
    from datetime import timedelta
    from sqlalchemy import update
    from app.experiments.home_overview import overview
    from app.pipeline.offline import build_index
    from app.schemas.models import utcnow
    from app.storage import db
    from app.storage.models import Run
    set_env(OPENAI_API_KEY="")
    index=build_index(test_cfg).index_version
    first=ask("어제 질문",index,"alice",None)
    db.execute(update(Run).where(Run.trace_id==first["trace_id"]).values(created_at=(utcnow()-timedelta(days=2)).isoformat()))
    ask("오늘 질문",index,"alice",None)
    data=overview("alice")
    assert data["arrival_counts"]["manual"]==2
    assert data["today_arrival_counts"]=={"manual":1,"submission":0}
    assert overview("bob")["today_arrival_counts"]["manual"]==1  # shared manual index traces stay team-visible
