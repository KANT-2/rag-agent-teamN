"""FastAPI Backend — RAG Core 를 HTTP 로 노출 (UI 외 스크립트/다른 도구에서 사용).

Google OAuth를 켜면 보호된 API 경로(/api/* 와 루트 경로)에 Google 로그인 세션이 필요하다.
긴 작업(인덱스 빌드, 실험 실행)은 jobs 큐에 넣고 job_id 를 반환한다 → Worker 가 처리.

    uvicorn app.api.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from app.api.auth import GoogleAuth, configure_google, current_owner, google_user
from app.api.web import OpenAIKey, browser_access, public, web
from app.api.workbench import router as workbench_router
from app.config import ROOT, PipelineConfig, get_settings
from app.experiments import lab_history, runner, setup
from app.observability.tracer import load_trace
from app.pipeline.index_store import list_indexes
from app.pipeline.online import run_query
from app.storage import db
from app.storage.artifacts import read_json
from app.workers.worker import enqueue, list_jobs


app = FastAPI(title="Brother RAG Research Lab API")
configure_google(app, GoogleAuth.from_env())
router = APIRouter()


class QueryRequest(BaseModel):
    question: str
    index_version: str
    config: dict[str, Any] = {}
    quick: dict[str, Any] | None = None  # 빠른 조정 {method, top_k, rerank, model_filter} (마지막 검색 단계·후처리에 적용)
    user: str = "api"
    generate: bool = True
    include_context: bool = False
    gold_pages: list[tuple[str, int]] | None = None


class BuildRequest(BaseModel):  # noqa: D101
    config: dict[str, Any] = {}
    user: str = "api"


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


def _pipeline_config(config: dict[str, Any], quick: dict[str, Any] | None = None) -> PipelineConfig:
    from app.pipeline.presets import apply_quick

    try:
        cfg = PipelineConfig.model_validate(config)
        return apply_quick(cfg, **quick) if quick else cfg
    except ValidationError as exc:
        raise HTTPException(422, detail=exc.errors(include_context=False, include_url=False)) from exc
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@router.get("/health")
def health() -> dict:
    db.get_conn().execute("SELECT 1")
    return {"ok": True}


@router.get("/indexes")
def indexes() -> list[dict]:
    return list_indexes(status=None)


@router.post("/indexes")
def build(req: BuildRequest, request: Request) -> dict:
    cfg = _pipeline_config(req.config)
    return {"job_id": enqueue("build_index", {"config_yaml": cfg.to_yaml()}, _actor(request, req.user))}


def _actor(request: Request, typed: str) -> str:
    """로그인했으면 계정 이메일, 아니면 화면에 입력한 이름."""
    return (google_user(request) or {}).get("email") or typed


def _bound_config(req: QueryRequest) -> tuple[PipelineConfig, list[str]]:
    """요청 설정을 고른 인덱스에 맞춘다: 인덱스 부분은 실제 인덱스의 것으로 (기록되는 설정 = 실제로 쓴 인덱스)."""
    from app.pipeline.index_store import index_pipeline
    from app.pipeline.presets import apply_quick, bind_to_index

    cfg = _pipeline_config(req.config)
    rows = db.query("SELECT * FROM index_versions WHERE index_version=? AND work_id IS NULL", (req.index_version,),
                    json_cols=("parse_config", "chunk_config", "embed_config"))
    if not rows:
        raise HTTPException(404, f"인덱스 {req.index_version} 가 없습니다.")
    try:
        cfg, notes = bind_to_index(cfg, index_pipeline(rows[0]))
        if req.quick:
            cfg = apply_quick(cfg, **req.quick)
        return cfg, notes
    except (ValidationError, ValueError) as exc:
        raise HTTPException(422, detail=f"이 인덱스에 맞는 설정을 만들 수 없습니다: {exc}") from exc


@router.post("/query")
def query(req: QueryRequest, key: OpenAIKey, request: Request) -> dict:
    cfg, notes = _bound_config(req)
    out = run_query(req.question, cfg, req.index_version, _actor(request, req.user),
                    generate=req.generate, gold_pages=req.gold_pages, openai_api_key=key,
                    include_context=req.include_context)
    return {**out, "config_notes": notes}


@web.post("/labs/retrieval")
def preview_retrieval(req: QueryRequest, key: OpenAIKey, request: Request) -> dict:
    cfg, notes = _bound_config(req)
    out = run_query(req.question, cfg, req.index_version, _actor(request, req.user), generate=False, openai_api_key=key)
    if not out.get("error"):
        out["history_id"] = lab_history.save("retrieval", current_owner(request), req.question,
                                             {"question": req.question, "index_version": req.index_version, "quick": req.quick},
                                             result_path=f"runs/{out['run_id']}.json")
    return {**out, "config_notes": notes}


_VISIBLE_RUN = (
    "NOT EXISTS (SELECT 1 FROM work_traces p LEFT JOIN rag_work w USING (work_id) "
    "WHERE p.trace_id=runs.trace_id AND w.owner IS NOT ?)"
)


@router.get("/runs")
def runs(response: Response, limit: Annotated[int, Query(ge=1, le=500)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
         experiment_id: str | None = None, source: str = "all", search: str = "", status: str = "",
         owner: Annotated[str | None, Depends(current_owner)] = None) -> list[dict]:
    """실행 목록. source: all | manual(직접 실행) | experiment(실험 배치). 전체 건수는 X-Total-Count 헤더."""
    where, params = [_VISIBLE_RUN], [owner]
    if experiment_id:
        where.append("experiment_id=? AND experiment_attempt IS "
                     "(SELECT active_attempt FROM experiments e WHERE e.experiment_id=runs.experiment_id)")
        params.append(experiment_id)
    if source == "manual":
        where.append("experiment_id IS NULL")
    elif source == "experiment":
        where.append("experiment_id IS NOT NULL")
    if search.strip():
        where.append("question LIKE ?")
        params.append(f"%{search.strip()}%")
    if status:
        where.append("status=?")
        params.append(status)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    total = db.get_conn().execute(f"SELECT COUNT(*) FROM runs{clause}", tuple(params)).fetchone()[0]
    response.headers["X-Total-Count"] = str(total)
    return db.query(f"SELECT * FROM runs{clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (*params, limit, offset), json_cols=("summary",))


@router.get("/runs/{run_id}")
def run_detail(run_id: str, owner: Annotated[str | None, Depends(current_owner)] = None) -> dict:
    rows = db.query(f"SELECT * FROM runs WHERE run_id=? AND {_VISIBLE_RUN}", (run_id, owner))
    if not rows:
        raise HTTPException(404)
    result = read_json(rows[0]["result_path"]) if rows[0]["result_path"] else None
    if result and isinstance(result.get("config"), dict) and result["config"].get("version") != 2:
        try:  # 예전(v1) 실행의 설정도 화면이 한 가지 모양으로 읽도록 변환해 준다 (원본은 config_v1 에)
            result["config_v1"] = result["config"]
            result["config"] = PipelineConfig.model_validate(result["config"]).model_dump()
        except (ValidationError, ValueError):
            pass
    return {"run": rows[0], "result": result}


@router.get("/traces/{trace_id}")
def trace(trace_id: str, owner: Annotated[str, Depends(current_owner)]) -> list[dict]:
    private = db.get_conn().execute(
        "SELECT w.owner FROM work_traces p LEFT JOIN rag_work w USING (work_id) WHERE p.trace_id=?", (trace_id,),
    ).fetchone()
    if private is not None and private["owner"] != owner:
        raise HTTPException(404, "실행 기록을 찾을 수 없습니다.")
    return load_trace(trace_id)


@router.get("/experiments")
def experiments(compact: bool = False) -> list[dict]:
    """compact=true 면 목록·차트에 필요 없는 설정 본문(config_yaml)을 뺀다."""
    rows = runner.list_experiments()
    if compact:
        for row in rows:
            row.pop("config_yaml", None)
    return rows


@router.get("/stage-settings")
def stage_settings() -> dict:
    return {"settings": setup.settings(), "server_openai": bool(get_settings().openai_api_key)}


@router.post("/stage-settings")
def save_stage_setting(req: setup.StageSetting) -> dict:
    try:
        return setup.save_setting(req)
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/experiments/comparison")
def compare_experiments(req: setup.Comparison, request: Request, tasks: BackgroundTasks, key: OpenAIKey) -> dict:
    try:
        result = setup.create_comparison(req, (google_user(request) or {}).get("email", "web"), key)
    except KeyError as exc:
        raise HTTPException(404, "저장한 설정을 찾을 수 없습니다.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if result["browser_key"] and key:
        tasks.add_task(setup.run_with_key, result["experiments"], key)
    return result


@router.post("/experiments/{exp_id}/continue-comparison")
def continue_comparison(exp_id: str, tasks: BackgroundTasks, key: OpenAIKey) -> dict:
    if not key:
        raise HTTPException(422, "접속 설정에 OpenAI API 키를 입력하세요.")
    try:
        experiment = runner.get_experiment(exp_id)
        comparison = (experiment["notes"] or {}).get("comparison", {})
        if not comparison.get("browser_key"):
            raise HTTPException(422, "브라우저 키로 실행하는 비교 실험을 선택하세요.")
        peer = runner.get_experiment(comparison["peer"])
    except KeyError as exc:
        raise HTTPException(404, "비교 실험을 찾을 수 없습니다.") from exc
    pair = [experiment, peer] if comparison["position"] == 0 else [peer, experiment]
    tasks.add_task(setup.run_with_key, [item["experiment_id"] for item in pair], key)
    return {"ok": True}


@router.post("/experiments")
def create_experiment(req: ExperimentRequest, request: Request) -> dict:
    owner = _actor(request, req.owner)
    try:
        exp_id = runner.create_experiment(req.name, owner, _pipeline_config(req.config, req.quick), req.dataset,
                                          req.purpose, req.hypothesis, req.parent_experiment_id, req.repeats,
                                          req.generate)
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(404, "평가 데이터셋 또는 기준 실험을 찾을 수 없습니다.") from exc
    job_id = enqueue("run_experiment", {"experiment_id": exp_id}, owner) if req.enqueue else None
    return {"experiment_id": exp_id, "job_id": job_id}


@router.get("/experiments/{exp_id}")
def experiment(exp_id: str) -> dict:
    try:
        return {"experiment": runner.get_experiment(exp_id), "results": runner.experiment_results(exp_id)}
    except KeyError:
        raise HTTPException(404)


@router.get("/experiments/{exp_id}/config")
def experiment_config(exp_id: str) -> dict:
    """실험에 쓴 파이프라인 설정(JSON). 새 실험이 기준 실험의 설정을 이어받을 때 쓴다."""
    try:
        return PipelineConfig.from_yaml_str(runner.get_experiment(exp_id)["config_yaml"]).model_dump()
    except KeyError:
        raise HTTPException(404)


@router.get("/jobs")
def jobs(limit: int = 50) -> list[dict]:
    return list_jobs(limit)


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    row = db.get_conn().execute(
        "SELECT job_id, status, progress, result, error FROM jobs WHERE job_id=?", (job_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    return db.row_to_dict(row, ("result",))


app.include_router(public, prefix="/api")
app.include_router(web, prefix="/api", dependencies=[Depends(browser_access)])
app.include_router(workbench_router, prefix="/api", dependencies=[Depends(browser_access)])
app.include_router(router, prefix="/api", dependencies=[Depends(browser_access)])
app.include_router(router, dependencies=[Depends(browser_access)])  # 스크립트용 루트 경로도 같은 인증

class FrontendAssets(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


web_root: Path = ROOT / "web"
if web_root.is_dir():
    app.mount("/assets", FrontendAssets(directory=web_root), name="web-assets")


@app.get("/", include_in_schema=False)
@app.get("/Artifacts", include_in_schema=False)
def home():
    index = web_root / "index.html"
    return FileResponse(index, headers={"Cache-Control": "no-cache"}) if index.is_file() else RedirectResponse("/docs")
