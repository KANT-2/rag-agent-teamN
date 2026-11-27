"""Experiment records read from the team git repository. Agents sync and read with a personal key;
people read, compare, reproduce and pin in the browser."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pathlib import Path
from pydantic import BaseModel, Field

from app.api.auth import bearer_token, google_settings
from app.api.deps import OpenAIKey, Owner, _check_api_key, browser_access, browser_session_only, http_errors
from app.records import store
from app.records.execution import RunRequest
from app.storage import api_keys


def record_access(request: Request) -> None:
    """Personal keys may write here (agents push records and ask for reproduction). Browsers as usual."""
    token = bearer_token(request)
    if token is not None and token.startswith(api_keys.PREFIX):
        _check_api_key(request, token, google_settings(request), allow_writes=True)
        return
    browser_access(request)


router = APIRouter(prefix="/records", dependencies=[Depends(record_access)])


@router.post("/run", status_code=202)
def run_experiment(body: RunRequest, owner: Owner, key: OpenAIKey):
    from app.records import execution
    with http_errors():
        return execution.request(body, owner, key)


@router.get("/runs/{job_id}")
def run_status(job_id: str, owner: Owner):
    from app.workers import queue
    with http_errors():
        return queue.get(job_id, kinds=(queue.RUN_RECORD,), owner=owner)


@router.get("/runs/{job_id}/files/{path:path}")
def run_file(job_id: str, path: str, owner: Owner):
    from app.records import execution
    with http_errors():
        return FileResponse(execution.result_file(job_id, owner, path), filename=Path(path).name,
                            media_type="application/octet-stream")


@router.get("")
def list_records(dataset: str | None = None, owner: str | None = None, agent: str | None = None,
                 reproduction: str | None = None, pinned: bool | None = None, q: str = "",
                 branch: str | None = None, include_reproductions: bool = False,
                 category: str | None = None, sort: str = "recent", scope: str = "all",
                 limit: Annotated[int, Query(ge=1, le=store.LIST_LIMIT)] = 50,
                 offset: Annotated[int, Query(ge=0)] = 0):
    return store.list_records(dataset=dataset, owner=owner, agent=agent, reproduction=reproduction, pinned=pinned,
                              query=q, branch=branch, include_reproductions=include_reproductions,
                              limit=limit, offset=offset, category=category, sort=sort, scope=scope)


@router.get("/summary")
def summary():
    return store.summary()


@router.get("/datasets")
def datasets():
    return store.datasets()


@router.get("/compare")
def compare(a: str, b: str):
    with http_errors():
        return store.compare(a, b)


class Publication(BaseModel):
    record_id: str = Field(pattern=r"^(rec_[0-9]{8}T[0-9]{6}_[0-9a-f]{8}|[0-9a-f]{64})$")
    branch: str = Field(min_length=1, max_length=200)
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")


@router.post("/sync")
def sync(owner: Owner, body: Publication | None = None):
    """Read new records from every remote branch of the team repository (lab push calls this after git push)."""
    with http_errors():
        return store.sync(owner, publication=body.model_dump() if body else None)


@router.get("/sync")
def last_sync():
    return store.last_sync()


@router.get("/{record_id}")
def detail(record_id: str):
    with http_errors():
        return store.get_record(record_id)


@router.get("/{record_id}/rows")
def rows(record_id: str, path: str, offset: Annotated[int, Query(ge=0)] = 0,
         limit: Annotated[int, Query(ge=1, le=store.ROW_LIMIT)] = 50):
    with http_errors():
        return store.read_rows(record_id, path, offset, limit)


@router.get("/{record_id}/view")
def record_view(record_id: str):
    from app.records import presentation
    with http_errors():
        return presentation.overview(record_id)


@router.get("/{record_id}/content")
def record_content(record_id: str, view: str, path: str = "", q: str = "", document: str = "",
                   page: Annotated[int, Query(ge=1)] = 1, level: str = "", offset: Annotated[int, Query(ge=0)] = 0,
                   limit: Annotated[int, Query(ge=1, le=50)] = 20):
    from app.records import presentation
    with http_errors():
        return presentation.content(record_id, view, path=path, offset=offset, limit=limit,
                                    query=q, document=document, page=page, level=level)


@router.get("/{record_id}/text")
def text(record_id: str, path: str):
    with http_errors():
        return store.read_text(record_id, path)


@router.get("/{record_id}/vectors")
def vectors(record_id: str, path: str = "index/vectors.npy",
            offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=20)] = 20):
    with http_errors():
        return store.vector_rows(record_id, path, offset, limit)


@router.get("/{record_id}/record.json")
def manifest(record_id: str):
    with http_errors():
        return store.get_record(record_id)["manifest"]


@router.get("/{record_id}/files/{path:path}")
def download(record_id: str, path: str):
    with http_errors():
        blob = store.file_path(record_id, path)
    return FileResponse(blob, filename=Path(path).name, media_type="application/octet-stream")


class ReproduceRequest(BaseModel):
    tolerance: float | None = Field(default=None, ge=0, le=1)


@router.post("/{record_id}/reproduce", status_code=202)
def reproduce(record_id: str, owner: Owner, body: ReproduceRequest | None = None):
    from app.records import reproduce as reproducing
    with http_errors():
        return reproducing.request(record_id, owner, body.tolerance if body else None)


class PinRequest(BaseModel):
    reason: str = Field(default="", max_length=2000)


@router.post("/{record_id}/pin", dependencies=[Depends(browser_session_only)])
def pin(record_id: str, body: PinRequest, owner: Owner):
    with http_errors():
        return store.pin(record_id, owner, body.reason)


@router.delete("/{record_id}/pin", dependencies=[Depends(browser_session_only)])
def unpin(record_id: str, owner: Owner):
    with http_errors():
        return store.unpin(record_id, owner)


@router.get('/{record_id}/original')
def original(record_id: str, document: str):
    import json
    from app.replays.store import graph, asset_bytes
    from app.replays.assets import Ref
    from app.records import gitrepo
    from sqlalchemy.exc import NoResultFound
    with http_errors():
        record = store.get_record(record_id)
        replay = graph(record) or {}
        entry = next((item for item in replay.get('original', []) if item['name'] == document), None)
        if not entry:
            raise NoResultFound('이 실험에 저장된 원본 문서가 없습니다.')
        ref = Ref.model_validate(entry['asset'])
        target = store.blob_path(ref.id)
        if not target.exists():
            repo = gitrepo.mirror()
            blob = gitrepo.text(['rev-parse', record['git_commit'] + ':' + ref.path], repo).strip()
            target = store._cache(ref.id, asset_bytes(repo, record_id, entry['asset'], blob))
        return FileResponse(target, media_type='application/pdf', filename=document, content_disposition_type='inline')
