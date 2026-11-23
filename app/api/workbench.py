"""HTTP access to a team member's hands-on RAG work."""
from typing import Annotated

import pymupdf
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response

from app.api.auth import current_owner
from app.api.web import OpenAIKey, pdf_page_png
from app.experiments import workbench
from app.mcp import oauth, snapshots

router = APIRouter(prefix="/rag-work")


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


@router.get("/mcp/snapshots")
def mcp_library(owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    return snapshots.library(owner)


@router.post("/mcp/prompts")
def mcp_prompts(req: snapshots.PromptCopyRequest, owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    return perform(snapshots.copy_prompts, owner, req)


@router.post("/mcp/connection")
def create_mcp_connection(owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return oauth.issue_connection(owner)


@router.delete("/mcp/connection", status_code=204)
def revoke_mcp_library_connections(owner: Owner) -> Response:
    oauth.revoke_connections(owner)
    return Response(status_code=204)


@router.post("")
def create(req: workbench.WorkRequest, owner: Owner) -> dict:
    return perform(workbench.create, req, owner)


@router.get("/{work_id}")
def get_work(work_id: str, owner: Owner) -> dict:
    return perform(workbench.get_work, work_id, owner)


@router.get("/{work_id}/steps/{stage}")
def detail(work_id: str, stage: str, owner: Owner,
           offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=50)] = 8,
           preview: bool = False, pdf_page: Annotated[int | None, Query(ge=1)] = None) -> dict:
    return perform(workbench.detail, work_id, owner, stage, offset, limit, preview, pdf_page)


@router.get("/{work_id}/pages/{page}/image", response_class=Response)
def source_page(work_id: str, page: int, owner: Owner) -> Response:
    path = perform(workbench.get_work_pdf, work_id, owner)
    with pymupdf.open(path) as pdf:
        image = pdf_page_png(pdf, page)
    return Response(image, media_type="image/png", headers={"Cache-Control": "private, no-cache"})


@router.post("/{work_id}/steps/{stage}")
def run(work_id: str, stage: str, req: workbench.StepRequest, owner: Owner, key: OpenAIKey) -> dict:
    return perform(workbench.run, work_id, owner, stage, req, key)


@router.post("/{work_id}/steps/{stage}/start", status_code=202)
def start(work_id: str, stage: str, req: workbench.StepRequest, owner: Owner, key: OpenAIKey,
          tasks: BackgroundTasks) -> dict:
    job = perform(workbench.start_job, work_id, owner, stage, req)
    tasks.add_task(workbench.run_job, job["job_id"], work_id, owner, stage, req, key)
    return job


@router.post("/{work_id}/jobs/{job_id}/cancel")
def cancel(work_id: str, job_id: str, owner: Owner) -> dict:
    return perform(workbench.cancel_job, work_id, owner, job_id)

@router.post("/{work_id}/comparison")
def compare(work_id: str, req: workbench.ComparisonRequest, owner: Owner) -> dict:
    return perform(workbench.compare, work_id, owner, req)


@router.get("/{work_id}/mcp-snapshots")
def mcp_snapshots(work_id: str, owner: Owner) -> dict:
    return perform(snapshots.list_pinned, work_id, owner)


@router.post("/{work_id}/mcp-snapshots", status_code=201)
def pin_mcp_snapshot(work_id: str, owner: Owner, req: snapshots.PinRequest) -> dict:
    return perform(snapshots.pin, work_id, owner, req)


@router.post("/{work_id}/mcp-snapshots/{snapshot_id}/approval")
def mcp_snapshot_approval(work_id: str, snapshot_id: str, owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return perform(oauth.issue_approval, work_id, owner, snapshot_id)


@router.get("/{work_id}/mcp-snapshots/{snapshot_id}/evidence/{item}")
def mcp_snapshot_evidence(work_id: str, snapshot_id: str, item: str, owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    perform(snapshots.lookup, snapshot_id, work_id, owner)
    return perform(snapshots.fetch, snapshot_id, item)


@router.delete("/{work_id}/mcp-snapshots/{snapshot_id}/connections", status_code=204)
def revoke_mcp_connections(work_id: str, snapshot_id: str, owner: Owner) -> Response:
    perform(snapshots.revoke, work_id, owner, snapshot_id)
    return Response(status_code=204)
