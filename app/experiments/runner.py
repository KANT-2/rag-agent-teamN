"""Experiment Runner.

관계: Experiment (설정 1개 + 데이터셋 1개) → Run (질문 1개 실행) → Stage Trace → Artifact

원칙
- 실험 설정(config_yaml)은 생성 후 변경하지 않는다. 바꾸려면 create_experiment(parent_experiment_id=기준 실험)
  으로 새 실험을 만든다. 기준 실험 대비 바뀐 설정 필드를 changed_fields 에 기록한다 → "무엇을 바꿨는가" 가 항상 남는다.
- 실패한 실험/질문도 지우지 않고 status=failed, error 로 보존한다.
- 실행할 때마다 새 실행 시도(active_attempt)를 만든다. 결과·요약은 마지막 시도 기준이다.
"""
from __future__ import annotations

from sqlalchemy import func, select, update
from app.storage.models import EvalResult, Experiment, Run, StageTrace

import time
from pathlib import Path
from typing import Any, Callable

from app.config import PipelineConfig, git_commit_sha, stable_hash
from sqlalchemy.exc import NoResultFound
from app.evaluation import metrics
from app.evaluation.dataset import load_dataset, load_dataset_path, verify_source_fingerprints
from app.evaluation.scoring import score_output
from app.observability.tracer import new_id
from app.pipeline.offline import BuildContext, build_index, require_pdf
from app.pipeline.online import run_query
from app.schemas.models import EvaluationCase, utcnow
from app.storage import db
from app.storage.artifacts import write_json
from app.storage.status import ExperimentStatus


def _is_steps(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, dict) and "op" in x for x in v)


def _is_named(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, dict) and "name" in x for x in v)


def diff_config(a: Any, b: Any, prefix: str = "") -> dict[str, list]:
    """두 설정의 차이. 연산자 목록은 연산자 순서가 바뀌면 목록째(연산자 이름들), 같으면 파라미터 단위로 비교한다.
    이름 있는 목록(청킹 계층·인덱스·검색 단계)은 이름으로 맞춰 비교한다.
    예) {"retrieval.search.retrievers": [["dense"], ["bm25"]], "post.0:rerank.params.top_k": [10, 5]}"""
    out: dict[str, list] = {}
    if isinstance(a, dict) and isinstance(b, dict):
        if "op" in a and "op" in b and a["op"] != b["op"]:
            out[prefix.rstrip(".")] = [a["op"], b["op"]]
            return out
        for k in sorted(set(a) | set(b)):
            if k == "name" and not prefix:
                continue
            out.update(diff_config(a.get(k), b.get(k), f"{prefix}{k}."))
        return out
    if _is_steps(a) and _is_steps(b):
        ops_a, ops_b = [x["op"] for x in a], [x["op"] for x in b]
        if ops_a != ops_b:
            out[prefix.rstrip(".")] = [ops_a, ops_b]
            return out
        for i, (x, y) in enumerate(zip(a, b)):
            out.update(diff_config(x, y, f"{prefix}{i}:{x['op']}."))
        return out
    if _is_named(a) and _is_named(b):
        na, nb = {x["name"]: x for x in a}, {x["name"]: x for x in b}
        if list(na) != list(nb):
            out[prefix.rstrip(".")] = [list(na), list(nb)]
            return out
        for name in na:
            out.update(diff_config(na[name], nb[name], f"{prefix}{name}."))
        return out
    if a != b:
        out[prefix.rstrip(".")] = [a, b]
    return out


def _load_questions(dataset_name: str, questions: list[str] | None,
                    dataset_path: Path | None = None) -> tuple[list[EvaluationCase], str]:
    if dataset_path is not None:
        return load_dataset_path(dataset_path)
    if questions is None:
        return load_dataset(dataset_name)
    return ([EvaluationCase(question_id=f"q{number}", question=question) for number, question in enumerate(questions, 1)],
            f"dv_{stable_hash(questions, 10)}")


def create_experiment(name: str, owner: str, cfg: PipelineConfig, dataset_name: str, purpose: str = "",
                      hypothesis: str = "", parent_experiment_id: str | None = None, repeats: int = 1,
                      generate: bool = True, *, questions: list[str] | None = None,
                      extra_notes: dict[str, Any] | None = None, dataset_path: Path | None = None) -> str:
    """dataset_path: evaluate the cases of this exact file (a record's dataset.jsonl) under `dataset_name`.
    The cases are copied into the experiment so it does not depend on the file afterwards."""
    exp_id = new_id("exp")
    changed = None
    if parent_experiment_id:
        parent = get_experiment(parent_experiment_id)
        changed = diff_config(PipelineConfig.from_yaml_str(parent["config_yaml"]).model_dump(), cfg.model_dump())
    cases, dv = _load_questions(dataset_name, questions, dataset_path)
    notes = {"repeats": repeats, "generate": generate}
    if dataset_path is not None:
        notes["remote_evaluation_cases"] = [case.model_dump(mode="json", exclude_unset=True) for case in cases]
        notes["evaluation_cases_version"] = dv
    if questions is not None:
        notes["questions"] = questions
    notes.update(extra_notes or {})
    db.add(Experiment(experiment_id=exp_id, name=name, owner=owner, created_at=utcnow().isoformat(), purpose=purpose,
        hypothesis=hypothesis, parent_experiment_id=parent_experiment_id, changed_fields=changed, config_yaml=cfg.to_yaml(),
        pipeline_config_hash=cfg.config_hash(), dataset_name=dataset_name, dataset_version=dv, git_commit_sha=git_commit_sha(),
        status=ExperimentStatus.CREATED, notes=notes))
    return exp_id


def get_experiment(exp_id: str) -> dict[str, Any]:
    record = db.row(select(Experiment).where(Experiment.experiment_id == exp_id))
    if record is None:
        raise NoResultFound("실험을 찾을 수 없습니다.")
    return record


_STATUS_COLUMNS = frozenset({"active_attempt", "index_version", "summary", "error"})  # 상태와 함께 바꾸는 열


def _set_status(exp_id: str, status: ExperimentStatus, **cols: Any) -> None:
    if unknown := set(cols) - _STATUS_COLUMNS:
        raise ValueError(f"실험 상태와 함께 바꿀 수 없는 열: {', '.join(sorted(unknown))}")
    db.execute(update(Experiment).where(Experiment.experiment_id == exp_id).values(status=status, **cols))


def run_experiment(exp_id: str, progress: Callable[[str], None] = lambda m: None, *,
                   openai_api_key: str | None = None) -> dict[str, Any]:
    with db.operation_lock("experiments", exp_id) as acquired:
        if not acquired:
            raise RuntimeError(f"실험 {exp_id} 가 이미 실행 중입니다")
        return _run_experiment(exp_id, progress, openai_api_key)


def _run_experiment(exp_id: str, progress: Callable[[str], None], openai_api_key: str | None) -> dict[str, Any]:
    exp = get_experiment(exp_id)
    if exp["status"] in (ExperimentStatus.RUNNING, ExperimentStatus.DONE):
        raise RuntimeError(f"실험 {exp_id} 상태가 {exp['status']} 입니다 (재실행하려면 복제하세요)")
    cfg = PipelineConfig.from_yaml_str(exp["config_yaml"])
    opts = exp.get("notes") or {}
    repeats, generate = int(opts.get("repeats", 1)), bool(opts.get("generate", True))
    try:
        questions = opts.get("questions")
        if opts.get("remote_evaluation_cases"):
            from app.evaluation.annotations import AnnotatedEvaluationCase
            cases = [AnnotatedEvaluationCase.model_validate(case) for case in opts["remote_evaluation_cases"]]
            dv = opts.get("evaluation_cases_version") or "remote_" + stable_hash(opts["remote_evaluation_cases"], 32)
        else:
            cases, dv = _load_questions(exp["dataset_name"], questions)
        if dv != exp["dataset_version"]:
            raise RuntimeError(f"데이터셋 {exp['dataset_name']} 이 실험 생성 이후 변경되었습니다 ({exp['dataset_version']} → {dv})")
        if opts.get('prebuilt_replay'):
            from app.replays.store import graph
            from app.records import store
            original_hashes = {item['name']: item['asset']['id'] for item in graph(store.get_record(opts['prebuilt_replay']))['original']}
            for case in cases:
                for doc in getattr(case, 'source_documents', []):
                    if original_hashes.get(doc['source_file']) != doc['sha256']:
                        raise ValueError('질문셋의 원본 문서 해시가 replay와 다릅니다.')
        else:
            verify_source_fingerprints(cases)
        attempt = new_id("eval")
        _set_status(exp_id, ExperimentStatus.RUNNING, active_attempt=attempt, index_version=None, summary=None, error=None)
        if opts.get("data"):  # 예전 웹 화면에서 고른 데이터로 만든 실험. 그 경로는 없앴다 (docs/agent-platform.md)
            raise RuntimeError("고른 데이터로 만든 예전 실험은 더 이상 실행하지 않습니다. lab run 으로 새 기록을 만드세요.")
        pdfs = [require_pdf(name) for name in opts["documents"]] if opts.get("documents") else None
        if opts.get('prebuilt_replay'):
            from app.replays.cache import ensure
            from app.pipeline.index_store import load_index
            iv = ensure(opts['prebuilt_replay'], exp['owner'] or 'experiment', progress)
            if load_index(iv).pipeline != cfg.index_part():
                raise ValueError('파싱·청킹·임베딩 설정이 저장된 벡터와 다릅니다. 새 벡터 자산을 생성하세요.')
        else:
            iv = build_index(cfg, exp["owner"] or "experiment", pdfs=pdfs, progress=progress,
                             openai_api_key=openai_api_key).index_version
        _set_status(exp_id, ExperimentStatus.RUNNING, index_version=iv)

        warmup_ms = _warmup(cfg, iv, openai_api_key)
        progress(f"warm-up {warmup_ms:.0f} ms (모델/인덱스 로딩 — 질문별 지연 시간에서 제외)")

        results: list[dict[str, Any]] = []
        for rep in range(repeats):
            for n, case in enumerate(cases, start=1):
                progress(f"[{rep + 1}/{repeats}] {n}/{len(cases)} {case.question_id}")
                res = _evaluate_case(case, rep, cfg, iv, exp, attempt, generate, openai_api_key)
                results.append(res)
                db.add(EvalResult(run_id=res["run_id"], experiment_id=exp_id, question_id=case.question_id, result=res))
        summary = metrics.aggregate(results)
        summary["repeats"] = repeats
        summary["warmup_ms"] = round(warmup_ms, 1)
        summary["cache"] = cache_summary(exp_id)
        summary["cache_enabled"] = cfg.cache.enabled
        with db.transaction():
            _set_status(exp_id, ExperimentStatus.DONE, summary=summary)
            _save_results(exp_id, summary, results)
        return summary
    except Exception as e:
        _set_status(exp_id, ExperimentStatus.FAILED, error=f"{type(e).__name__}: {e}")
        raise


def _evaluate_case(case: EvaluationCase, repeat: int, cfg: PipelineConfig, iv: str, exp: dict[str, Any],
                   attempt: str, generate: bool, openai_api_key: str | None) -> dict[str, Any]:
    """질문 하나를 실행하고 문항별 결과(검색 지표·답변·검증·지연·비용)를 만든다."""
    gold = {(case.gold_source_file, p) for p in case.gold_pdf_pages} if case.gold_source_file else set()
    t0 = time.perf_counter()
    out = run_query(case.question, cfg, iv, exp["owner"] or "experiment", experiment_id=exp["experiment_id"],
                    question_id=case.question_id, generate=generate, include_context=True,
                    gold_pages=sorted(gold) if cfg.mode == "gold_context" else None,
                    openai_api_key=openai_api_key, experiment_attempt=attempt)
    return score_output(case, out, repeat=repeat, fallback_latency_ms=(time.perf_counter() - t0) * 1000)



def cache_summary(exp_id: str) -> dict[str, Any]:
    records = db.rows(select(StageTrace.stage_name, func.count().label("n"), func.sum(StageTrace.cache_hit).label("hits"),
        func.sum(func.coalesce(StageTrace.cache_saved_ms, 0)).label("saved_ms"),
        func.sum(func.coalesce(StageTrace.cache_saved_cost, 0)).label("saved_cost"))
        .join(Run, Run.trace_id == StageTrace.trace_id)
        .join(Experiment, (Experiment.experiment_id == Run.experiment_id) & Run.experiment_attempt.is_(Experiment.active_attempt))
        .where(Run.experiment_id == exp_id, StageTrace.cache_hit.is_not(None))
        .group_by(StageTrace.stage_name).order_by(func.min(StageTrace.seq)))
    return {record["stage_name"]: {"lookups": record["n"], "hits": record["hits"] or 0,
        "hit_rate": round((record["hits"] or 0) / record["n"], 4) if record["n"] else None,
        "saved_ms": round(record["saved_ms"], 1), "saved_cost": round(record["saved_cost"], 6)} for record in records}


def _warmup(cfg: PipelineConfig, iv: str, openai_api_key: str | None = None) -> float:
    """첫 질문에 모델 로딩 시간이 섞이면 P95 가 왜곡되므로, 측정 전에 한 번 로딩한다."""
    from app import operators
    from app.pipeline.index_store import load_index

    t0 = time.perf_counter()
    idx = load_index(iv)
    ctx = BuildContext(cfg, openai_api_key)
    steps = [("retrieve", r) for stage in cfg.retrieval for r in stage.retrievers] + [("post", s) for s in cfg.post]
    for slot, step in steps:
        op = operators.get(slot, step.op)
        if slot == "retrieve" and op.needs_embedding:
            embedder = idx.indexes[step.params["index"]].embedder
            embed = operators.get("embed", embedder.op)
            params = embed.parse(embedder.params)
            # Remote embeddings have no local model to load. A synthetic request is billable
            # even when every real question is already present in the embedding cache.
            if not embed.is_provider_scoped(params):
                embed.fn(params, ctx).embed_query("warmup")
        if op.warmup is not None:
            op.warmup(op.parse(step.params), idx)
    return (time.perf_counter() - t0) * 1000


def experiment_results(exp_id: str, run_id: str | None = None) -> list[dict[str, Any]]:
    statement = select(EvalResult.result).join(Experiment, Experiment.experiment_id == EvalResult.experiment_id)        .outerjoin(Run, Run.run_id == EvalResult.run_id).where(EvalResult.experiment_id == exp_id,
            Run.experiment_attempt.is_(Experiment.active_attempt))
    if run_id is not None:
        statement = statement.where(EvalResult.run_id == run_id)
    return [record["result"] for record in db.rows(statement.order_by(Run.created_at, Run.run_id))]


def _save_results(exp_id: str, summary: dict[str, Any], results: list[dict[str, Any]]) -> None:
    write_json(f"experiments/{exp_id}/results.json",
               {"experiment": get_experiment(exp_id), "summary": summary, "results": results})
