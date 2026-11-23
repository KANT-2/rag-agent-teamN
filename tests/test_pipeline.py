"""파이프라인 통합 (샘플 PDF + hash 임베딩 + 임베디드 Qdrant + Mock LLM — API 키 불필요)."""

from sqlalchemy import func, select
from app.storage.models import EvalResult, IndexVersionRecord, Job, Run
import json
import threading
from contextlib import contextmanager

import pytest
from conftest import set_chunk, set_method
from qdrant_client import QdrantClient

from sqlalchemy.exc import NoResultFound
from app.evaluation.dataset import load_dataset
from app.experiments.runner import (
    create_experiment,
    experiment_results,
    get_experiment,
    run_experiment,
    set_answer_judgement,
)
from app.observability.tracer import Tracer
from app.pipeline.offline import build_index
from app.pipeline.online import run_query
from app.storage import db, trace_records, vector_store
from app.storage.artifacts import list_artifacts, read_array, read_json
from app.workers import queue, worker


def test_index_versioning_no_overwrite(lab_env, test_cfg):
    a = build_index(test_cfg, "t")
    again = build_index(test_cfg, "t")
    assert again.index_version == a.index_version                    # 같은 설정 → 재사용
    set_chunk(test_cfg, size=300)
    b = build_index(test_cfg, "t")
    assert b.index_version != a.index_version                       # 설정 변경 → 새 인덱스
    rows = db.rows(select(IndexVersionRecord.index_version, IndexVersionRecord.status))
    assert {r["index_version"] for r in rows} == {a.index_version, b.index_version}
    assert all(r["status"] == "ready" for r in rows)
    # offline 단계도 Trace 에 남는다
    names = [s["stage_name"] for s in trace_records.load_stages(a.trace_id)]
    assert {"pdf_parsing", "chunking", "embedding", "vector_indexing"} <= set(names)
    prefix = f"indexes/{a.index_version}"
    assert read_json(f"{prefix}/manifest.json")["status"] == "ready"
    assert read_array(f"{prefix}/vectors.npy").shape == (a.chunk_count, a.embedding_dim)
    assert not (lab_env / "artifacts" / "indexes").exists()


def test_large_trace_payloads_keep_their_stage_and_use_sqlite(lab_env):
    tracer = Tracer()
    with tracer.stage("same_name") as outer:
        with tracer.stage("same_name") as inner:
            inner.output = {"text": "가" * 2000}
        outer.output = {"text": "나" * 2000}

    refs = [stage["output_reference"] for stage in trace_records.load_stages(tracer.trace_id)]
    assert [read_json(ref["artifact"])["text"][0] for ref in refs] == ["나", "가"]
    assert len(list_artifacts("traces", tracer.trace_id)) == 2
    assert not (lab_env / "artifacts" / "traces").exists()


@pytest.mark.parametrize("entry_point", ["build", "query", "experiment"])
def test_index_restored_in_an_empty_vector_store(lab_env, test_cfg, monkeypatch, entry_point):
    initial = build_index(test_cfg, "t")
    iv = initial.index_version
    _dataset(lab_env)

    @contextmanager
    def other_store(index_version):
        client = QdrantClient(path=str(lab_env / "another-qdrant"))
        try:
            yield client
        finally:
            client.close()

    def unexpected_embedding(*a, **kw):
        pytest.fail("기존 인덱스를 복원할 때 임베딩을 다시 만들었습니다")

    monkeypatch.setattr(vector_store, "client_for", other_store)
    monkeypatch.setattr("app.pipeline.offline.embed_passages_cached", unexpected_embedding)
    if entry_point == "build":
        assert build_index(test_cfg, "t") == initial
    elif entry_point == "experiment":
        exp_id = create_experiment("restore", "t", test_cfg, "smoke")
        assert run_experiment(exp_id)["n_errors"] == 0

    out = run_query("MFC-B200DW 용지 걸림", test_cfg, iv, generate=False)
    assert "error" not in out, out.get("error")
    assert out["retrieval"]
    with other_store(iv) as client:
        assert client.count(vector_store.collection_name(iv), exact=True).count == initial.chunk_count
    assert build_index(test_cfg, "t") == initial


@pytest.mark.parametrize("method", ["dense", "bm25", "hybrid"])
def test_run_query_end_to_end(lab_env, test_cfg, method):
    iv = build_index(test_cfg, "t").index_version
    test_cfg = set_method(test_cfg, method)
    out = run_query("MFC-B200DW 용지 걸림 해결 방법", test_cfg, iv, "t")
    assert "error" not in out, out.get("error")
    assert out["query"]["model_filter"] == ["MFC-B200DW"]
    # 모델 필터가 실제로 적용됨: 다른 모델 전용 청크는 결과에 없다
    assert all("MFC-B200DW" in r["applicable_models"] for r in out["retrieval"])
    assert out["validation"]["status"] == "valid"
    saved = db.row(select(Run.result_path).where(Run.run_id == out["run_id"]))
    assert read_json(saved["result_path"])["generation"] == out["generation"]
    stages = [s["stage_name"] for s in trace_records.load_stages(out["trace_id"])]
    for s in ["query_processing", "context_assembly", "prompt_construction", "llm_generation", "citation_validation"]:
        assert s in stages
    assert all(s["status"] == "ok" for s in trace_records.load_stages(out["trace_id"]))
    # 프롬프트에 실제 근거 본문이 들어갔다
    assert out["context"][0]["text"] in out["messages"][1]["content"]


def test_llm_only_has_no_context(lab_env, test_cfg):
    iv = build_index(test_cfg, "t").index_version
    test_cfg.mode = "llm_only"
    out = run_query("토너 교체 방법", test_cfg, iv, "t")
    assert "[근거]" not in out["messages"][-1]["content"]
    assert out["validation"]["status"] == "insufficient_evidence"


def test_failed_run_is_recorded(lab_env, test_cfg):
    iv = build_index(test_cfg, "t").index_version
    test_cfg.generation.op = "openai"
    test_cfg.generation.params["model"] = ""
    out = run_query("토너", test_cfg, iv, "t")
    assert out["error"]
    run = db.row(select(Run).where(Run.run_id == out["run_id"]))
    assert run["status"] == "error"
    assert any(s["status"] == "error" for s in trace_records.load_stages(out["trace_id"]))


def test_cancelled_run_is_recorded_and_raised(lab_env, test_cfg):
    from app.cancellation import JobCancelled, cancellation_scope

    iv = build_index(test_cfg, "t").index_version

    def cancel() -> None:
        raise JobCancelled("취소")

    with cancellation_scope(cancel), pytest.raises(JobCancelled):
        run_query("토너", test_cfg, iv, "t")
    run = db.row(select(Run.status, Run.error))
    assert run["status"] == "cancelled" and "JobCancelled" in run["error"]


def test_binding_to_an_index_only_absorbs_reference_mismatches(lab_env, test_cfg):
    from pydantic import ValidationError

    from app.pipeline.presets import bind_to_index, presets_for_config

    other = {**test_cfg.index_part(), "indexes": [{**test_cfg.index_part()["indexes"][0], "name": "other"}]}
    bound, notes = bind_to_index(test_cfg, other)
    assert notes and bound.retrieval[0].retrievers[0].params["index"] == "other"
    broken = test_cfg.model_copy(deep=True)
    broken.context.params["top_k"] = 0      # 파라미터 오류는 인덱스 불일치가 아니다
    with pytest.raises(ValidationError, match="문맥"):
        bind_to_index(broken, test_cfg.index_part())
    with pytest.raises(ValueError):
        presets_for_config({**test_cfg.model_dump(), "context": {"op": "budget", "params": {"top_k": 0}}})


def _dataset(lab_env):
    cases = [{"question_id": "s1", "question": "MFC-B200DW 용지 걸림", "gold_source_file": "sample_manual.pdf",
              "gold_pdf_pages": [2], "origin": "smoke"},
             {"question_id": "s2", "question": "TS-05 오류", "gold_source_file": "sample_manual.pdf",
              "gold_pdf_pages": [3], "origin": "smoke"}]
    (lab_env / "data" / "eval" / "smoke.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases),
                                                            encoding="utf-8")


def test_experiment_runner_and_preservation(lab_env, test_cfg):
    _dataset(lab_env)
    e1 = create_experiment("base", "alice", test_cfg, "smoke")
    s1 = run_experiment(e1)
    assert s1["n_questions"] == 2 and s1["hit@10"] is not None
    with pytest.raises(RuntimeError):
        run_experiment(e1)                                     # 완료된 실험 재실행 금지 (복제해야 함)
    test_cfg = set_method(test_cfg, "bm25")
    e2 = create_experiment("bm25", "bob", test_cfg, "smoke", parent_experiment_id=e1)
    assert get_experiment(e2)["changed_fields"] == {"retrieval.search.retrievers": [["dense"], ["bm25"]]}
    run_experiment(e2)
    # 이전 실험 결과는 그대로 유지
    assert len(experiment_results(e1)) == 2 and len(experiment_results(e2)) == 2
    assert get_experiment(e1)["summary"] == s1
    key = f"experiments/{e1}/results.json"
    assert read_json(key)["experiment"]["status"] == "done"
    run = experiment_results(e1)[0]
    summary = set_answer_judgement(e1, run["run_id"], True)
    assert summary["warmup_ms"] == s1["warmup_ms"]
    assert read_json(key)["results"][0]["answer_correct"] is True


def test_dataset_change_detected(lab_env, test_cfg):
    _dataset(lab_env)
    e = create_experiment("x", "a", test_cfg, "smoke")
    with open(lab_env / "data" / "eval" / "smoke.jsonl", "a", encoding="utf-8") as f:
        f.write('\n{"question_id": "s3", "question": "q"}')
    with pytest.raises(RuntimeError, match="변경"):
        run_experiment(e)
    assert get_experiment(e)["status"] == "failed"


def test_experiment_retry_keeps_reports_on_one_attempt(lab_env, test_cfg, monkeypatch):
    from app.experiments import runner

    exp_id = create_experiment("retry", "alice", test_cfg, "직접 입력", questions=["용지 걸림"])

    def interrupt(_):
        raise RuntimeError("interrupted after saving runs")

    with monkeypatch.context() as context:
        context.setattr(runner.metrics, "aggregate", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            run_experiment(exp_id)
    old = experiment_results(exp_id)[0]["run_id"]

    summary = run_experiment(exp_id)
    result, = experiment_results(exp_id)
    assert result["run_id"] != old
    assert summary["n_questions"] == summary["cache"]["llm_generation"]["lookups"] == 1
    assert db.scalar(select(func.count()).select_from(EvalResult).where(EvalResult.experiment_id == exp_id)) == 2
    with pytest.raises(NoResultFound):
        set_answer_judgement(exp_id, old, True)


def test_concurrent_workers_do_not_double_claim(lab_env):
    ids = [queue.enqueue("noop", {}, "t")["job_id"] for _ in range(20)]
    claimed: list[str] = []
    lock = threading.Lock()

    def take():
        while True:
            with queue.claim(**worker.LANES["team"]) as job:
                if job is None:
                    return
                with lock:
                    claimed.append(job["job_id"])

    threads = [threading.Thread(target=take) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == sorted(ids)                      # 모두 정확히 한 번씩


def test_worker_recovers_only_interrupted_operations(lab_env, test_cfg):
    _dataset(lab_env)
    exp_id = create_experiment("recovery", "t", test_cfg, "smoke")
    job_id = queue.enqueue("run_experiment", {"experiment_id": exp_id}, "t")["job_id"]

    def statuses():
        return (
            db.scalar(select(Job.status).where(Job.job_id == job_id)),
            get_experiment(exp_id)["status"],
            db.scalar(select(IndexVersionRecord.status)),
        )

    def interrupt_during_build(message):
        if message.startswith("파싱"):
            worker.recover_stale()
            assert statuses() == ("running", "running", "building")
            raise KeyboardInterrupt

    with queue.claim(**worker.LANES["team"]) as job:
        assert job["job_id"] == job_id
        with pytest.raises(KeyboardInterrupt):
            run_experiment(exp_id, progress=interrupt_during_build)
    worker.recover_stale()
    assert statuses() == ("failed", "failed", "failed")
    assert build_index(test_cfg).status == "ready"


def test_two_users_experiments_isolated(lab_env, test_cfg):
    _dataset(lab_env)
    a = create_experiment("a", "alice", test_cfg, "smoke")
    b = create_experiment("b", "bob", test_cfg, "smoke")
    run_experiment(a)
    run_experiment(b)
    ra = {r["run_id"] for r in experiment_results(a)}
    rb = {r["run_id"] for r in experiment_results(b)}
    assert ra and rb and not ra & rb
    assert load_dataset("smoke")[1] == get_experiment(a)["dataset_version"]
