"""팀 실험: 데이터셋 실험·A/B 비교, 저장된 단계 설정, 작업 큐, 개요. (팀이 함께 보는 기록이다)"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from app.api.deps import OpenAIKey, actor, http_errors
from app.config import PipelineConfig, get_settings
from app.experiments import runner, setup
from app.pipeline.offline import list_pdfs
from app.pipeline.presets import apply_quick
from app.storage import db
from app.workers.worker import enqueue, list_jobs

router = APIRouter()


@router.get("/overview")
def overview() -> dict:
    conn = db.get_conn()
    counts = conn.execute(
        "SELECT (SELECT COUNT(*) FROM index_versions WHERE work_id IS NULL) AS indexes, "
        "(SELECT COUNT(*) FROM experiments) AS experiments, (SELECT COUNT(*) FROM runs) AS runs"
    ).fetchone()
    job_counts = {row["status"]: row["n"] for row in conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")}
    return {**dict(counts), "documents": len(list_pdfs()), "jobs": list_jobs(10), "job_counts": job_counts}


@router.get("/jobs")
def jobs(limit: int = 50) -> list[dict]:
    return list_jobs(limit)


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    row = db.get_conn().execute("SELECT job_id, status, progress, result, error FROM jobs WHERE job_id=?",
                                (job_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    return db.row_to_dict(row, ("result",))


# ---------------------------------------------------------------------------
# 데이터셋 실험
# ---------------------------------------------------------------------------
class ExperimentRequest(BaseModel):
    name: str
    owner: str
    dataset: str
    config: dict[str, Any] = {}
    quick: dict[str, Any] | None = None
    purpose: str = ""
    hypothesis: str = ""
    parent_experiment_id: str | None = None
    repeats: int = 1
    generate: bool = True
    enqueue: bool = True


@router.get("/experiments")
def experiments(compact: bool = False) -> list[dict]:
    """compact=true 면 목록·차트에 필요 없는 설정 본문(config_yaml)을 뺀다."""
    rows = runner.list_experiments()
    if compact:
        for row in rows:
            row.pop("config_yaml", None)
    return rows


@router.post("/experiments")
def create_experiment(req: ExperimentRequest, request: Request) -> dict:
    owner = actor(request, req.owner)
    with http_errors():
        cfg = PipelineConfig.model_validate(req.config)
        cfg = apply_quick(cfg, **req.quick) if req.quick else cfg
    with http_errors("평가 데이터셋 또는 기준 실험을 찾을 수 없습니다."):
        exp_id = runner.create_experiment(req.name, owner, cfg, req.dataset, req.purpose, req.hypothesis,
                                          req.parent_experiment_id, req.repeats, req.generate)
    job_id = enqueue("run_experiment", {"experiment_id": exp_id}, owner) if req.enqueue else None
    return {"experiment_id": exp_id, "job_id": job_id}


@router.get("/experiments/{exp_id}")
def experiment(exp_id: str) -> dict:
    with http_errors("실험을 찾을 수 없습니다."):
        return {"experiment": runner.get_experiment(exp_id), "results": runner.experiment_results(exp_id)}


@router.get("/experiments/{exp_id}/config")
def experiment_config(exp_id: str) -> dict:
    """실험에 쓴 파이프라인 설정(JSON). 새 실험이 기준 실험의 설정을 이어받을 때 쓴다."""
    with http_errors("실험을 찾을 수 없습니다."):
        return PipelineConfig.from_yaml_str(runner.get_experiment(exp_id)["config_yaml"]).model_dump()


class Judgement(BaseModel):
    run_id: str
    correct: bool | None


@router.post("/experiments/{exp_id}/judgements")
def judge(exp_id: str, judgement: Judgement) -> dict:
    """사람이 판정한 답변 정답 여부 (None 이면 판정 취소)."""
    with http_errors("실험 문항을 찾을 수 없습니다."):
        return runner.set_answer_judgement(exp_id, judgement.run_id, judgement.correct)


# ---------------------------------------------------------------------------
# 저장된 단계 설정과 A/B 비교
# ---------------------------------------------------------------------------
@router.get("/stage-settings")
def stage_settings() -> dict:
    return {"settings": setup.settings(), "server_openai": bool(get_settings().openai_api_key)}


@router.post("/stage-settings")
def save_stage_setting(req: setup.StageSetting) -> dict:
    with http_errors():
        return setup.save_setting(req)


@router.post("/experiments/comparison")
def compare_experiments(req: setup.Comparison, request: Request, tasks: BackgroundTasks, key: OpenAIKey) -> dict:
    """같은 질문으로 A·B 두 설정을 실행한다. 개인 키를 쓰면 서버 큐 대신 이 요청의 백그라운드 작업으로 돈다."""
    with http_errors("저장한 설정을 찾을 수 없습니다."):
        result = setup.create_comparison(req, actor(request, "local"), key)
    if result["browser_key"] and key:
        tasks.add_task(setup.run_with_key, result["experiments"], key)
    return result


@router.post("/experiments/{exp_id}/continue-comparison", status_code=202)
def continue_comparison(exp_id: str, tasks: BackgroundTasks, key: OpenAIKey) -> dict:
    """개인 키로 돌던 비교가 멈췄을 때 (탭을 닫는 등) 같은 키로 이어서 실행한다."""
    if not key:
        raise HTTPException(422, "접속 설정에 OpenAI API 키를 입력하세요.")
    with http_errors("비교 실험을 찾을 수 없습니다."):
        pair = setup.comparison_pair(exp_id)
    tasks.add_task(setup.run_with_key, pair, key)
    return {"experiments": pair}
