"""Browser controls for the team's pinned Portal submission."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.deps import OpenAIKey, Owner, browser_session_only, http_errors
from app.submission import selection

router = APIRouter(prefix="/submissions", dependencies=[Depends(browser_session_only)])


class CandidateRequest(BaseModel):
    work_id: str = Field(min_length=1, max_length=120)
    revision: int = Field(ge=0)


class ActivateRequest(CandidateRequest):
    index_version: str = Field(min_length=1, max_length=120)


class FinishRequest(BaseModel):
    portal_evaluation_completed: Literal[True]


@router.get("")
def submissions(owner: Owner) -> dict:
    return selection.overview(owner)


@router.get("/candidates/{work_id}")
def candidate(work_id: str, owner: Owner, request: Request) -> dict:
    with http_errors():
        return selection.candidate(work_id, owner, getattr(request.app.state, "submission_commit_sha", None))


@router.post("/index", status_code=202)
def official_index(req: CandidateRequest, owner: Owner, key: OpenAIKey) -> dict:
    with http_errors():
        return selection.queue_official_index(req.work_id, req.revision, owner, key)


@router.post("/activate", status_code=201)
def activate(req: ActivateRequest, owner: Owner, request: Request) -> dict:
    with http_errors():
        return selection.activate(req.work_id, req.revision, req.index_version, owner,
                                  getattr(request.app.state, "submission_commit_sha", None))


@router.post("/{submission_id}/finish")
def finish(submission_id: str, req: FinishRequest, owner: Owner) -> dict:
    with http_errors():
        try:
            return selection.finish(submission_id, owner)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
