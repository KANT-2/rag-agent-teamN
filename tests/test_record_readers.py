import json

import pytest

from app.records import compare, presentation, question_views, report_views, store, work_views


def write_rows(path, rows):
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    return path


def test_stored_grades_coverage_and_prompt_labels(tmp_path, monkeypatch):
    rows = [{"question_id": "q", "answer": "answer", "answer_correct": False,
             "semantic_review": {"reason": "missing step"}, "context_evidence_complete": True},
            {"question_id": "q", "repeat": 1, "context_evidence_complete": False},
            {"question_id": "z", "context_evidence_complete": None}]
    path = write_rows(tmp_path / "results.jsonl", rows)
    prompt = write_rows(tmp_path / "prompt", [{"question_id": "q", "output": {"labels": {"C1": "chunk7"}}}])
    files = {"results.jsonl": path, "stages/prompt_construction.jsonl": prompt}
    record = {"record_id": "r", "manifest": {"files": files}}
    monkeypatch.setattr(store, "file_path", lambda rid, name: files[name])
    summary = presentation._questions(record, 0, 10, "", False, True)["items"]
    assert [(r["answer_correct"], r["grading_reason"]) for r in summary] == [(False, "missing step"), (None, None), (None, None)]
    detail = presentation._questions(record, 0, 1, "", True, False)["items"][0]
    repeated = presentation._questions(record, 0, 1, "", True, False, "q", 1)
    assert repeated["total"] == 1 and repeated["items"][0]["repeat"] == 1
    assert repeated["source_offset"] == 1
    assert presentation._questions(record, 0, 1, "", True, False, "z", 7)["items"] == []
    assert detail["citation_labels"] == {"C1": "chunk7"}
    assert question_views.context_coverage(str(path)) == {"scored": 2, "complete": 1, "total": 3}
    _, samples = question_views.metric_samples(str(path))
    assert samples["answer_accuracy"] == (0, 1) and samples["hit@5"] == (0, 0)


def test_grade_only_transitions_filter_before_paging(tmp_path, monkeypatch):
    paths = {}
    for name, values in (("a", [False, True, True, None]), ("b", [True, False, True, False])):
        paths[name] = write_rows(tmp_path / name, [{"question_id": str(i), "answer_correct": v} for i, v in enumerate(values)])
    base = dict(title="test", owner="", dataset_name="", dataset_version="v1", config_hash="", commit_sha="", metrics={})
    monkeypatch.setattr(store, "get_record", lambda key: {**base, "record_id": key})
    monkeypatch.setattr(store, "file_path", lambda rid, name: paths[rid])
    monkeypatch.setattr(store, "config_text", lambda rid: None)
    assert not compare.file_question_changes(str(paths["a"]), str(paths["b"]))["changes"]
    for kind, qid in (("corrected", "0"), ("answer_regressed", "1")):
        questions = store.compare("a", "b", answer_transition=kind, questions_only=True, limit=1)["questions"]
        assert questions["common"] == 4 and questions["all_changes"] == 2
        assert questions["counts"][kind] == questions["total"] == 1
        assert questions["changes"][0]["question_id"] == qid


def test_all_work_attempts_and_nested_collection_pages(tmp_path):
    path = write_rows(tmp_path / "work", [{"stage": "chunking", "payload": {"rows": list(range(87)), "extra": [9]}},
                                           {"stage": "chunking", "payload": {"answer": "done"}}])
    assert [r["index"] for r in work_views.runs(str(path))] == [0, 1]
    assert work_views.items(str(path), 0, "", 80, 20)["items"] == list(range(80, 87))
    assert work_views.items(str(path), 0, "extra", 0, 20)["total"] == 1
    assert work_views.items(str(path), 1, "", 0, 20)["properties"] == {"answer": "done"}
    with pytest.raises(ValueError):
        work_views.items(str(path), 2, "", 0, 20)


def test_paired_report_filters_preserve_unscored_rows_and_total(tmp_path, monkeypatch):
    rows = [{"id": f"q{i}", "question": "특수 질문" if i == 4 else "일반", "group": str(i % 2),
             "previous": {"complete": a}, "new": {"complete": b}} for i, (a, b) in enumerate(
                 [(None, True), (True, True), (True, False), (False, True), (False, True)])]
    path = write_rows(tmp_path / "paired", rows)
    monkeypatch.setattr(store, "file_path", lambda rid, name: path)
    name = "files/study.jsonl"
    assert report_views.paired_material({"record_id": "r", "manifest": {"files": {name: {}}}}) == name
    all_rows = report_views.paired_page(path, 3, 2, "", "", "")
    assert all_rows["items"] == rows[3:] and all_rows["total"] == 5
    assert all_rows["change_counts"] == dict(improved=2, regressed=1, unscored=1, same=1)
    for query in ("특수", "Q4"):
        assert report_views.paired_page(path, 0, 1, query, "0", "improved")["items"] == [rows[4]]


def test_report_condition_counts_use_each_observed_population(tmp_path):
    path = write_rows(tmp_path / "report", [
        {"before_ce_complete": None, "before_ce_sources": 5, "before_ce_prompt_tokens": None},
        {"before_ce_complete": True, "before_ce_sources": None, "before_ce_prompt_tokens": 100},
        {"before_ce_complete": False, "before_ce_sources": 7, "before_ce_prompt_tokens": 0}])
    assert report_views._condition_measures(str(path)) == [
        dict(condition="before_ce", complete=1, scored=2, sources=12, source_rows=2, tokens=100, token_rows=2)]
