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
