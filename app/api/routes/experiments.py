"""팀 실험: 데이터셋 실험·A/B 비교, 저장된 단계 설정, 작업 큐, 개요. (팀이 함께 보는 기록이다)"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from typing import Annotated, Literal
from pydantic import BaseModel

from app.api.deps import OpenAIKey, Owner, actor, http_errors
from app.config import PipelineConfig, get_settings
from app.experiments import notes, plans, runner, setup
from app.experiments.runner import ExperimentRequest
from app.storage import db
from app.workers import queue

router = APIRouter()


@router.get("/experiments/work-comparisons")
def legacy_work_comparisons(owner: Owner) -> list[dict]:
    from app.experiments.workbench.records import legacy_comparisons
    return legacy_comparisons(owner)


@router.get("/overview")
def overview(owner: Owner = "local") -> dict:
    return runner.overview(owner)


@router.get("/jobs")
def jobs(limit: int = 50, include_personal: bool = False, owner: Owner = "local") -> list[dict]:
    if not include_personal:
        return queue.list_team(limit)
    from app.experiments.transit import station_for_job
    return [{**job, "station": station_for_job(job)} for job in queue.list_visible(owner, limit)]


@router.get("/jobs/summary")
def job_summary(owner: Owner = "local") -> dict:
    return queue.visible_counts(owner)


@router.post("/jobs/{job_id}/acknowledge")
def acknowledge_job(job_id: str, owner: Owner) -> dict:
    with http_errors():
        return queue.acknowledge(job_id,owner)


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    with http_errors():
        return queue.get(job_id, kinds=queue.TEAM_KINDS)


@router.get("/experiments")
def experiments(compact: bool = False) -> list[dict]:
    """compact=true 면 목록·차트에 필요 없는 설정 본문(config_yaml)을 뺀다."""
    return runner.list_experiments(compact=compact)


@router.post("/experiments")
def create_experiment(req: ExperimentRequest, request: Request) -> dict:
    with http_errors():
        return runner.create_from_request(req, actor(request, req.owner))


@router.get("/experiments/{exp_id}")
def experiment(exp_id: str, owner: Owner, include_results: bool = True) -> dict:
    # 실험 행과 결과를 한 읽기 트랜잭션(같은 스냅샷)에서 읽는다. 따로 읽으면 그 사이 다시 실행이 시작될 때
    # 이전 시도의 '완료' 상태와 새 시도 기준(active_attempt)의 빈 결과가 함께 나갈 수 있다.
    with http_errors(), db.session():
        from app.remote_sync.service import provenance
        from app.experiments import viewer
        return {"experiment": {**runner.get_experiment(exp_id, compact=not include_results),'provenance':provenance('experiment',exp_id,owner)},
                "job": viewer.latest_job(exp_id), "results": runner.experiment_results(exp_id) if include_results else []}


@router.get('/experiments/{exp_id}/results')
def experiment_result_page(exp_id: str, comparison: str | None = None,
                           offset: Annotated[int, Query(ge=0)] = 0,
                           limit: Annotated[int, Query(ge=1, le=100)] = 40,
                           search: str = Query('', max_length=240),
                           view: Literal['all', 'changed', 'improved', 'regressed', 'errors', 'unjudged'] = 'all') -> dict:
    from app.experiments import viewer
    with http_errors(), db.session():
        return viewer.result_page(exp_id, comparison, offset=offset, limit=limit, search=search, view=view)


@router.get('/experiments/{exp_id}/results/{run_id}')
def experiment_result_detail(exp_id: str, run_id: str) -> dict:
    from app.experiments import viewer
    with http_errors(), db.session():
        return viewer.result_detail(exp_id, run_id)


@router.get("/experiments/{exp_id}/config")
def experiment_config(exp_id: str) -> dict:
    """실험에 쓴 파이프라인 설정(JSON). 새 실험이 기준 실험의 설정을 이어받을 때 쓴다."""
    with http_errors():
        return PipelineConfig.from_yaml_str(runner.get_experiment(exp_id)["config_yaml"]).model_dump()


@router.put("/experiments/{exp_id}/name")
def rename_experiment(exp_id: str, req: runner.ExperimentRename) -> dict:
    with http_errors():
        return runner.rename_experiment(exp_id, req)


class Judgement(BaseModel):
    run_id: str
    correct: bool | None


@router.post("/experiments/{exp_id}/judgements")
def judge(exp_id: str, judgement: Judgement) -> dict:
    """사람이 판정한 답변 정답 여부 (None 이면 판정 취소)."""
    with http_errors():
        return runner.set_answer_judgement(exp_id, judgement.run_id, judgement.correct)


# ---------------------------------------------------------------------------
# 사람이 쓰는 실험 결과 기록 (자동 실행 결과와 따로 저장)
# ---------------------------------------------------------------------------
@router.get("/experiment-notes")
def experiment_notes() -> list[dict]:
    """실험별 기록 요약 (판단·결정·수정 시각). 실험 목록에 붙여 보여 준다."""
    return notes.list_notes()


@router.get("/experiments/{exp_id}/note")
def experiment_note(exp_id: str) -> dict:
    """기록과 실행 사실. 아직 기록이 없으면 note 가 null."""
    with http_errors():
        return notes.get_note(exp_id)


@router.put("/experiments/{exp_id}/note")
def save_experiment_note(exp_id: str, req: notes.SaveNote, request: Request) -> dict:
    """기록 저장. base_revision 이 지금 revision 과 다르면 409 (본문의 current 에 서버 내용)."""
    with http_errors():
        return notes.save_note(exp_id, req, actor(request, req.author))


@router.get("/experiments/{exp_id}/note/revisions")
def experiment_note_revisions(exp_id: str) -> list[dict]:
    with http_errors():
        return notes.revisions(exp_id)


@router.get("/experiments/{exp_id}/compare/{other_id}")
def compare_notes(exp_id: str, other_id: str) -> dict:
    """두 실험의 가설·설정 차이·지표·기록을 나란히 본다."""
    with http_errors():
        return notes.compare(exp_id, other_id)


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
    with http_errors():
        result = setup.create_comparison(req, actor(request, "local"), key)
    if result["browser_key"] and key:
        tasks.add_task(setup.run_with_key, result["experiments"], key)
    return result


@router.post("/experiments/plan/preview")
def preview_plan(plan: plans.Plan, owner: Owner) -> dict:
    """새 실험을 만들기 전에 A 재사용 여부, A·B 가 쓸 데이터, B 에서 바뀌는 항목을 보여 준다."""
    with http_errors():
        return plans.preview(plan, owner)


@router.post('/experiments/plan/base')
def experiment_base(choice: plans.BaseChoice, owner: Owner) -> dict:
    with http_errors():
        return plans.describe_base(choice, owner)


@router.post("/experiments/plan")
def create_plan(plan: plans.Plan, request: Request, owner: Owner, key: OpenAIKey) -> dict:
    """기준 A와 변경한 B를 같은 영속 작업 큐에서 실행한다."""
    with http_errors():
        result = plans.create(plan, owner, key, author=actor(request, plan.owner or "web"))
    return result


@router.post("/experiments/{exp_id}/continue-comparison", status_code=202)
def continue_comparison(exp_id: str, tasks: BackgroundTasks, key: OpenAIKey) -> dict:
    """개인 키로 돌던 비교가 멈췄을 때 (탭을 닫는 등) 같은 키로 이어서 실행한다."""
    if not key:
        raise HTTPException(422, "접속 설정에 OpenAI API 키를 입력하세요.")
    with http_errors():
        pair = setup.comparison_pair(exp_id)
    tasks.add_task(setup.run_with_key, pair, key)
    return {"experiments": pair}
