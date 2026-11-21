"""Experiment Runner.

관계: Experiment (설정 1개 + 데이터셋 1개) → Run (질문 1개 실행) → Stage Trace → Artifact

원칙
- 실험 설정(config_yaml)은 생성 후 변경하지 않는다. 바꾸려면 clone_experiment() 로 새 실험을 만든다.
- clone 시 원본 대비 바뀐 설정 필드를 changed_fields 에 기록한다 → "무엇을 바꿨는가" 가 항상 남는다.
- 실패한 실험/질문도 지우지 않고 status=failed, error 로 보존한다.
"""
from __future__ import annotations

import time
from typing import Any, Callable

from app.config import PipelineConfig, git_commit_sha, index_version_id, stable_hash
from app.evaluation import metrics
from app.evaluation.dataset import load_dataset
from app.observability.tracer import new_id
from app.pipeline.index_store import ensure_vector_index
from app.pipeline.offline import BuildContext, build_index, dataset_version, get_index_row, list_pdfs
from app.pipeline.online import run_query
from app.schemas.models import EvaluationCase, utcnow
from app.storage import db
from app.storage.artifacts import write_json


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


def _load_questions(dataset_name: str, questions: list[str] | None) -> tuple[list[EvaluationCase], str]:
    if questions is None:
        return load_dataset(dataset_name)
    return ([EvaluationCase(question_id=f"q{number}", question=question) for number, question in enumerate(questions, 1)],
            f"dv_{stable_hash(questions, 10)}")


def create_experiment(name: str, owner: str, cfg: PipelineConfig, dataset_name: str, purpose: str = "",
                      hypothesis: str = "", parent_experiment_id: str | None = None, repeats: int = 1,
                      generate: bool = True, *, questions: list[str] | None = None) -> str:
    exp_id = new_id("exp")
    changed = None
    if parent_experiment_id:
        parent = get_experiment(parent_experiment_id)
        changed = diff_config(PipelineConfig.from_yaml_str(parent["config_yaml"]).model_dump(), cfg.model_dump())
    _, dv = _load_questions(dataset_name, questions)
    notes = {"repeats": repeats, "generate": generate}
    if questions is not None:
        notes["questions"] = questions
    db.get_conn().execute(
        "INSERT INTO experiments (experiment_id, name, owner, created_at, purpose, hypothesis, parent_experiment_id,"
        " changed_fields, config_yaml, pipeline_config_hash, dataset_name, dataset_version, git_commit_sha, status, notes)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (exp_id, name, owner, utcnow().isoformat(), purpose, hypothesis, parent_experiment_id,
         db.dumps(changed) if changed is not None else None, cfg.to_yaml(), cfg.config_hash(), dataset_name, dv,
         git_commit_sha(), "created", db.dumps(notes)),
    )
    return exp_id


def get_experiment(exp_id: str) -> dict[str, Any]:
    rows = db.query("SELECT * FROM experiments WHERE experiment_id=?", (exp_id,),
                    json_cols=("changed_fields", "summary", "notes"))
    if not rows:
        raise KeyError(exp_id)
    return rows[0]


def list_experiments() -> list[dict[str, Any]]:
    return db.query("SELECT * FROM experiments ORDER BY created_at DESC", json_cols=("changed_fields", "summary", "notes"))


def _set_status(exp_id: str, status: str, **cols: Any) -> None:
    sets = ", ".join(["status=?"] + [f"{k}=?" for k in cols])
    db.get_conn().execute(f"UPDATE experiments SET {sets} WHERE experiment_id=?", (status, *cols.values(), exp_id))


def run_experiment(exp_id: str, progress: Callable[[str], None] = lambda m: None, *,
                   openai_api_key: str | None = None) -> dict[str, Any]:
    with db.operation_lock("experiments", exp_id) as acquired:
        if not acquired:
            raise RuntimeError(f"실험 {exp_id} 가 이미 실행 중입니다")
        return _run_experiment(exp_id, progress, openai_api_key)


def _run_experiment(exp_id: str, progress: Callable[[str], None], openai_api_key: str | None) -> dict[str, Any]:
    exp = get_experiment(exp_id)
    if exp["status"] in ("running", "done"):
        raise RuntimeError(f"실험 {exp_id} 상태가 {exp['status']} 입니다 (재실행하려면 복제하세요)")
    cfg = PipelineConfig.from_yaml_str(exp["config_yaml"])
    opts = exp.get("notes") or {}
    repeats, generate = int(opts.get("repeats", 1)), bool(opts.get("generate", True))
    try:
        questions = opts.get("questions")
        cases, dv = _load_questions(exp["dataset_name"], questions)
        if dv != exp["dataset_version"]:
            raise RuntimeError(f"데이터셋 {exp['dataset_name']} 이 실험 생성 이후 변경되었습니다 ({exp['dataset_version']} → {dv})")
        iv = index_version_id(cfg, dataset_version(list_pdfs()))
        _set_status(exp_id, "running", index_version=iv)
        row = get_index_row(iv)
        if not row or row["status"] != "ready" or cfg.cache.mode_for("index") not in ("read_write", "read"):
            progress(f"인덱스 {iv} 빌드")
            build_index(cfg, exp["owner"] or "experiment", progress=progress, openai_api_key=openai_api_key)
        elif any(r.op == "dense" for st in cfg.retrieval for r in st.retrievers):
            if ensure_vector_index(iv):
                progress(f"인덱스 {iv} 의 저장된 벡터를 현재 Qdrant 에 복원했습니다")

        warmup_ms = _warmup(cfg, iv, openai_api_key)
        progress(f"warm-up {warmup_ms:.0f} ms (모델/인덱스 로딩 — 질문별 지연 시간에서 제외)")

        results: list[dict[str, Any]] = []
        for rep in range(repeats):
            for n, case in enumerate(cases, start=1):
                progress(f"[{rep + 1}/{repeats}] {n}/{len(cases)} {case.question_id}")
                gold = {(case.gold_source_file, p) for p in case.gold_pdf_pages} if case.gold_source_file else set()
                t0 = time.perf_counter()
                out = run_query(case.question, cfg, iv, exp["owner"] or "experiment", experiment_id=exp_id,
                                question_id=case.question_id, generate=generate,
                                gold_pages=sorted(gold) if cfg.mode == "gold_context" else None,
                                openai_api_key=openai_api_key)
                retrieved = [{"chunk_id": r["chunk_id"], "source_file": r["source_file"], "pdf_pages": r["pdf_pages"],
                              "rank": r["rank"]} for r in out.get("retrieval", [])]
                rank = metrics.first_relevant_rank(retrieved, gold) if gold else None
                gen = out.get("generation") or {}
                res = {
                    "question_id": case.question_id, "repeat": rep, "run_id": out["run_id"], "trace_id": out["trace_id"],
                    "question": case.question, "category": case.question_category, "answerable": case.answerable,
                    "has_gold": bool(gold), "gold_pages": sorted(gold), "retrieved": retrieved, "first_gold_rank": rank,
                    "hit_at": {str(k): metrics.hit_at_k(rank, k) for k in (1, 3, 5, 10)},
                    "rr_at": {str(k): metrics.reciprocal_rank(rank, k) for k in (5, 10)},
                    "recall_at": {str(k): metrics.recall_at_k(retrieved, gold, k) for k in (1, 3, 5, 10)},
                    "ndcg@5": metrics.ndcg_at_k(retrieved, gold, 5),
                    "answer": out.get("final_answer") if questions is not None else gen.get("answer"),
                    "reference_answer": case.reference_answer,
                    "validation_status": (out.get("validation") or {}).get("status"),
                    "answer_correct": None,  # 사람이 Comparison 화면에서 판정 (자동 판정 아님)
                    "latency_ms": out.get("total_ms", (time.perf_counter() - t0) * 1000),
                    "input_tokens": gen.get("input_tokens", 0), "output_tokens": gen.get("output_tokens", 0),
                    "cost_usd": gen.get("cost_usd"), "error": out.get("error"),
                }
                results.append(res)
                db.get_conn().execute("INSERT INTO eval_results (run_id, experiment_id, question_id, result) VALUES (?,?,?,?)",
                                      (out["run_id"], exp_id, case.question_id, db.dumps(res)))
        summary = metrics.aggregate(results)
        summary["repeats"] = repeats
        summary["warmup_ms"] = round(warmup_ms, 1)
        summary["cache"] = cache_summary(exp_id)
        summary["cache_enabled"] = cfg.cache.enabled
        with db.transaction():
            _set_status(exp_id, "done", summary=db.dumps(summary))
            _save_results(exp_id, summary, results)
        return summary
    except Exception as e:
        _set_status(exp_id, "failed", error=f"{type(e).__name__}: {e}")
        raise


def cache_summary(exp_id: str) -> dict[str, Any]:
    """실험의 실행들에서 단계별 캐시 적중률과 아낀 시간·비용. 지연 시간이 캐시로 줄었는지 판단하는 근거."""
    rows = db.query(
        "SELECT s.stage_name, COUNT(*) AS n, SUM(s.cache_hit) AS hits, SUM(COALESCE(s.cache_saved_ms, 0)) AS saved_ms,"
        " SUM(COALESCE(s.cache_saved_cost, 0)) AS saved_cost FROM stage_traces s JOIN runs r ON r.trace_id = s.trace_id"
        " WHERE r.experiment_id=? AND s.cache_hit IS NOT NULL GROUP BY s.stage_name ORDER BY MIN(s.seq)", (exp_id,))
    return {r["stage_name"]: {"lookups": r["n"], "hits": r["hits"] or 0,
                              "hit_rate": round((r["hits"] or 0) / r["n"], 4) if r["n"] else None,
                              "saved_ms": round(r["saved_ms"], 1), "saved_cost": round(r["saved_cost"], 6)}
            for r in rows}


def _warmup(cfg: PipelineConfig, iv: str, openai_api_key: str | None = None) -> float:
    """첫 질문에 모델 로딩 시간이 섞이면 P95 가 왜곡되므로, 측정 전에 한 번 로딩한다."""
    from app import operators
    from app.core.reranking.cross_encoder import _load as load_reranker
    from app.pipeline.index_store import load_bm25, load_index

    t0 = time.perf_counter()
    idx = load_index(iv)
    ctx = BuildContext(cfg, openai_api_key)
    for st in cfg.retrieval:
        for r in st.retrievers:
            if r.op == "dense":
                step = idx.indexes[r.params["index"]].embedder
                op = operators.get("embed", step.op)
                op.fn(op.parse(step.params), ctx).embed_query("warmup")
            elif r.op == "bm25":
                p = r.params
                load_bm25(iv, p["tokenizer"], p["k1"], p["b"], p["idf"], index=p["index"])
    for step in cfg.post:
        if step.op == "rerank":
            load_reranker(step.params["model"])
    return (time.perf_counter() - t0) * 1000


def experiment_results(exp_id: str) -> list[dict[str, Any]]:
    rows = db.query("SELECT result FROM eval_results WHERE experiment_id=? ORDER BY rowid", (exp_id,), json_cols=("result",))
    return [r["result"] for r in rows]


def _save_results(exp_id: str, summary: dict[str, Any], results: list[dict[str, Any]]) -> None:
    write_json(f"experiments/{exp_id}/results.json",
               {"experiment": get_experiment(exp_id), "summary": summary, "results": results})


def set_answer_judgement(exp_id: str, run_id: str, correct: bool | None) -> dict[str, Any]:
    """사람이 답변 정확도를 판정 → 결과 갱신 후 요약 재계산 (판정 자체는 설정이 아니므로 수정 허용)."""
    with db.transaction() as conn:
        row = db.query("SELECT result FROM eval_results WHERE run_id=? AND experiment_id=?", (run_id, exp_id),
                       json_cols=("result",))
        if not row:
            raise KeyError(run_id)
        res = row[0]["result"]
        res["answer_correct"] = correct
        conn.execute("UPDATE eval_results SET result=? WHERE run_id=?", (db.dumps(res), run_id))
        exp = get_experiment(exp_id)
        results = experiment_results(exp_id)
        summary = {**(exp["summary"] or {}), **metrics.aggregate(results)}
        conn.execute("UPDATE experiments SET summary=? WHERE experiment_id=?", (db.dumps(summary), exp_id))
        if exp["status"] == "done":
            _save_results(exp_id, summary, results)
    return summary
