import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.evaluation.annotations import AnnotatedEvaluationCase, EvidenceUnit
from app.evaluation.dataset import load_dataset_path, verify_source_fingerprints
from app.evaluation.evidence import normalize_anchor_text, score_evidence
from app.evaluation.metrics import aggregate, page_ndcg_at_k, score_context, score_retrieval
from app.evaluation.replay import score_saved_database
from app.evaluation.scoring import score_output


def unit(anchors=None):
    return EvidenceUnit(unit_id="maximum", description="Timer maximum is five minutes", alternatives=[{
        "source_file": "manual.pdf", "pdf_pages": [422], "all_of": anchors or ["조명타이머", "5분"]}])


def record(text, *, page=422, source="manual.pdf", cid="chunk"):
    return {"chunk_id": cid, "source_file": source, "pdf_pages": [page], "text": text, "rank": 1}


def test_same_page_intro_is_not_answer_evidence():
    gold = {("manual.pdf", 422)}
    intro = [record("LCD 백라이트 On 유지 시간을 설정합니다.")]
    assert score_retrieval(intro, gold)["hit_at"]["1"]
    context = score_context(intro, gold, [unit()])
    assert context["context_page_hit"]
    assert context["context_evidence_complete"] is False
    assert context["context_evidence_unit_recall"] == 0
    assert score_context([record("조명타이머: 10초 / 30초 / 1분 / 2분 / 3분 / 5분")], gold, [unit()])["context_evidence_complete"]


def test_evidence_cannot_borrow_words_from_other_records_or_sources():
    fragments = [record("조명타이머", cid="a"), record("5분", cid="b")]
    assert not score_evidence(fragments, [unit()])["evidence_complete"]
    assert not score_evidence([record("조명타이머 5분", source="other.pdf")], [unit()])["evidence_complete"]
    assert not score_evidence([record("조명타이머 5분", page=421)], [unit()])["evidence_complete"]


def test_normalization_preserves_distinct_fax_codes_and_units():
    assert normalize_anchor_text("５ 분\n") == "5분"
    activate = unit(["*51"])
    assert not score_evidence([record("비활성화 코드 #51")], [activate])["evidence_complete"]
    assert score_evidence([record("활성화 코드 *51")], [activate])["evidence_complete"]
    assert not score_evidence([record("조명타이머 5초")], [unit()])["evidence_complete"]


def test_page_ndcg_is_invariant_to_two_equivalent_chunkings():
    gold = {("manual.pdf", 1), ("manual.pdf", 2)}
    combined = [{"source_file": "manual.pdf", "pdf_pages": [1, 2]}]
    split = [{"source_file": "manual.pdf", "pdf_pages": [1]}, {"source_file": "manual.pdf", "pdf_pages": [2]}]
    assert page_ndcg_at_k(combined, gold, 5) == page_ndcg_at_k(split, gold, 5) == 1
    assert page_ndcg_at_k(split + split, gold, 5) == 1  # Duplicate pages add no gain.
    wrong_source = [{"source_file": "other.pdf", "pdf_pages": [1, 2]}]
    assert page_ndcg_at_k(wrong_source, gold, 5) == 0


def generation_row(category="full", status="insufficient_evidence", review=None):
    return {"answer": "[근거 부족]", "answerable": category == "full", "corpus_answerability": category,
            "validation_status": status, "response_judgement": review, "latency_ms": 1,
            "input_tokens": 10, "output_tokens": 5, "has_gold": False, "error": None}


def test_abstention_declared_is_not_automatically_total_refusal():
    out = aggregate([generation_row()])
    assert out["abstention_on_answerable_rate"] == 1
    assert out["false_abstention_rate"] is None
    assert out["n_response_behaviors_judged"] == 0
    rows = [generation_row(review="partial"), generation_row(review="abstained"),
            generation_row("partial", review="abstained"), generation_row("false_premise", review="abstained"),
            generation_row("absent", review="abstained")]
    out = aggregate(rows)
    assert out["false_abstention_rate"] == .5  # Only the two full-answer questions.
    assert out["correct_abstention_rate"] == 1
    assert out["partial_answer_rate"] == .2
    assert out["n_partial_source_generation"] == out["n_false_premise_generation"] == 1


def test_known_model_mismatch_is_an_unsupported_answer():
    out = aggregate([generation_row(status="model_mismatch")])
    assert out["unsupported_answer_rate"] == out["model_mismatch_rate"] == 1


def test_error_cannot_improve_all_attempt_metrics():
    gold = {("manual.pdf", 1)}
    good = {"has_gold": True, "latency_ms": 10, "error": None,
            **score_retrieval([record("answer", page=1)], gold)}
    failed = {"has_gold": True, "latency_ms": 2000, "error": "TimeoutError", **score_retrieval([], gold)}
    out = aggregate([good, failed])
    assert out["hit@1"] == 1  # Preserve the old success-conditional field.
    assert out["hit@1_all_attempts"] == .5
    assert out["error_rate"] == .5 and out["n_retrieval_attempts"] == 2
    assert out["latency_p95_ms"] == 10
    assert out["latency_p95_ms_all_attempts"] == pytest.approx(1900.5)


def test_scorer_distinguishes_unmeasured_context_from_empty_context():
    case = AnnotatedEvaluationCase(question_id="q", question="q", gold_source_file="manual.pdf",
                                  gold_pdf_pages=[422], gold_evidence_units=[unit()])
    missing = score_output(case, {"retrieval": [record("조명타이머 5분")]})
    empty = score_output(case, {"retrieval": [record("조명타이머 5분")], "context": []})
    assert missing["context_evidence_complete"] is None
    assert empty["context_evidence_complete"] is False
    assert empty["retrieval_evidence_complete"] is True


def test_audit_annotations_keep_absent_and_partial_cases_out_of_full_gold():
    base = Path(__file__).resolve().parents[1] / "data/eval"
    cases, _ = load_dataset_path(base / "audit_20261124.jsonl")
    assert len(cases) == 41 and len({c.question_id for c in cases}) == 41
    assert sum(c.corpus_answerability == "full" for c in cases) == 29
    assert sum(c.corpus_answerability == "absent" for c in cases) == 10
    assert all(not c.gold_evidence_units and not c.gold_pdf_pages for c in cases if c.corpus_answerability == "absent")
    assert all(c.gold_evidence_units for c in cases if c.corpus_answerability == "full")
    partial = next(c for c in cases if c.question_id == "audit-40")
    assert partial.corpus_answerability == "partial" and not partial.answerable
    assert next(c for c in cases if c.question_id == "audit-18").historical_observation["response_judgement"] == "partial"
    controls, _ = load_dataset_path(base / "audit_controls_20261124.jsonl")
    assert len(controls) == 2 and all(c.historical_observation["observed_validation"] == "valid" for c in controls)
    with pytest.raises(ValidationError, match="Absent"):
        AnnotatedEvaluationCase(question_id="bad", question="bad", corpus_answerability="absent", gold_evidence_units=[unit()])


def test_read_only_replay_filters_configs_includes_success_and_preserves_db(tmp_path):
    path = tmp_path / "saved.sqlite3"
    case = AnnotatedEvaluationCase(question_id="q", question="question", gold_source_file="manual.pdf", gold_pdf_pages=[422],
                                  corpus_answerability="full", gold_evidence_units=[unit()])
    with sqlite3.connect(path) as con:
        con.executescript("CREATE TABLE runs(run_id TEXT,trace_id TEXT,question TEXT,pipeline_config_hash TEXT,index_version TEXT,created_at TEXT,total_ms REAL,result_path TEXT,error TEXT); CREATE TABLE artifacts(path TEXT,payload BLOB);")
        for run, config, status in [("r1", "old", "insufficient_evidence"), ("r2", "current", "valid")]:
            output = {"run_id":run,"trace_id":run,"retrieval":[record("조명타이머 5분")],"context":[record("조명타이머 5분")],
                      "generation":{"answer":"answer"},"validation":{"status":status},"total_ms":10}
            con.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)", (run,run,"question",config,"idx",run,10,run,None))
            con.execute("INSERT INTO artifacts VALUES(?,?)", (run,json.dumps(output).encode()))
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    report = score_saved_database(path,[case],config_hash="current",latest_per_question=True)
    assert [r["run_id"] for r in report["results"]] == ["r2"]
    assert report["summary"]["context_evidence_complete_rate"] == 1
    assert report["summary"]["abstention_on_answerable_rate"] == 0
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    all_runs = score_saved_database(path,[case])
    assert all_runs["summary"]["n_questions"] == 2
    assert set(all_runs["summary_by_config"]) == {"old","current"}


def test_changed_source_cannot_reuse_reviewed_gold(tmp_path):
    p = tmp_path / "manual.pdf"
    p.write_bytes(b"reviewed source")
    case = AnnotatedEvaluationCase(question_id="q", question="q", source_documents=[{
        "source_file":"manual.pdf", "sha256":hashlib.sha256(p.read_bytes()).hexdigest()}])
    assert verify_source_fingerprints([case], tmp_path)["manual.pdf"]
    p.write_bytes(b"changed source")
    with pytest.raises(ValueError, match="re-review"):
        verify_source_fingerprints([case], tmp_path)


def test_retrieval_only_experiment_still_measures_final_context(lab_env, test_cfg):
    from app.experiments.runner import create_experiment, run_experiment, experiment_results
    row = {"question_id":"q","question":"MFC-B200DW 용지 걸림","gold_source_file":"sample_manual.pdf","gold_pdf_pages":[2],
           "gold_evidence_units":[{"unit_id":"action","description":"remove drum","alternatives":[{"source_file":"sample_manual.pdf","pdf_pages":[2],"all_of":["드럼"]}]}]}
    (lab_env / "data/eval/audit.jsonl").write_text(json.dumps(row,ensure_ascii=False))
    experiment = create_experiment("audit","test",test_cfg,"audit",generate=False)
    summary = run_experiment(experiment)
    result = experiment_results(experiment)[0]
    assert result["context_evaluated"] is True and summary["n_context_evidence_scored"] == 1
    assert result["answer"] is None and summary["n_generation_completed"] == 0
