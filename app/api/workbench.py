"""HTTP access to a team member's hands-on RAG work."""
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request

from app.api.auth import google_user
from app.api.web import OpenAIKey
from app.experiments import workbench

router = APIRouter(prefix="/rag-work")


def current_owner(request: Request) -> str:
    return (google_user(request) or {}).get("email", "local")


Owner = Annotated[str, Depends(current_owner)]


def perform(action, *args):
    try:
        return action(*args)
    except workbench.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, exc.args[0]) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/catalog")
def catalog() -> dict:
    return workbench.catalog()


@router.get("")
def list_work(owner: Owner) -> list[dict]:
    return workbench.list_work(owner)


@router.post("")
def create(req: workbench.WorkRequest, owner: Owner) -> dict:
    return perform(workbench.create, req, owner)


@router.get("/{work_id}")
def get_work(work_id: str, owner: Owner) -> dict:
    return perform(workbench.get_work, work_id, owner)


@router.get("/{work_id}/steps/{stage}")
def detail(work_id: str, stage: str, owner: Owner,
           offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=50)] = 8) -> dict:
    return perform(workbench.detail, work_id, owner, stage, offset, limit)


@router.post("/{work_id}/steps/{stage}")
def run(work_id: str, stage: str, req: workbench.StepRequest, owner: Owner, key: OpenAIKey) -> dict:
    return perform(workbench.run, work_id, owner, stage, req, key)


@router.post("/{work_id}/steps/{stage}/start", status_code=202)
def start(work_id: str, stage: str, req: workbench.StepRequest, owner: Owner, key: OpenAIKey,
          tasks: BackgroundTasks) -> dict:
    job = perform(workbench.start_job, work_id, owner, stage, req)
    tasks.add_task(workbench.run_job, job["job_id"], work_id, owner, stage, req, key)
    return job


@router.post("/{work_id}/comparison")
def compare(work_id: str, req: workbench.ComparisonRequest, owner: Owner) -> dict:
    return perform(workbench.compare, work_id, owner, req)
