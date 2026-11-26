"""Incoming HTTP-only imports. Bearer key authentication is mandatory even in local mode."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.api.auth import bearer_token, google_settings
from app.api.deps import _check_api_key, http_errors
from app.api.http import read_body
from app.config import get_settings
from app.remote_sync import service
from app.remote_sync.schema import MAX_MANIFEST, Manifest, json_loads
from app.workers import queue


def import_owner(request: Request) -> str:
    if not get_settings().imports_enabled:
        raise HTTPException(404, "원격 가져오기가 꺼져 있습니다.")
    token = bearer_token(request)
    if not token:
        raise HTTPException(401, "개인 API 키로 인증해 주세요.", headers={"WWW-Authenticate": "Bearer"})
    _check_api_key(request, token, google_settings(request), allow_writes=True)
    return request.state.api_key_owner


ImportOwner = Annotated[str, Depends(import_owner)]
router = APIRouter(prefix="/imports", dependencies=[Depends(import_owner)])


@router.post("/check")
async def check(request: Request, owner: ImportOwner):
    raw = await read_body(request, MAX_MANIFEST)
    if raw is None:
        raise HTTPException(413, "manifest가 너무 큽니다.")
    with http_errors():
        manifest = Manifest.model_validate(json_loads(raw))
        return await run_in_threadpool(service.preflight, manifest, owner)


@router.post("", status_code=202)
async def upload(request: Request, owner: ImportOwner):
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/zip":
        raise HTTPException(415, "ZIP 묶음을 application/zip 본문으로 보내 주세요.")
    limit = get_settings().import_max_mb * 1024 * 1024
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError:
        raise HTTPException(400, "업로드 크기 헤더가 올바르지 않습니다.") from None
    if length < 0:
        raise HTTPException(400, "업로드 크기 헤더가 올바르지 않습니다.")
    if length > limit:
        raise HTTPException(413, "업로드 크기 상한을 넘었습니다.")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=service.staging_dir(), suffix=".zip", delete=False) as stream:
            temporary = Path(stream.name)
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "업로드 크기 상한을 넘었습니다.")
                await run_in_threadpool(stream.write, chunk)
        with http_errors():
            return await run_in_threadpool(service.queue_import, temporary, owner)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


@router.get("")
def history(owner: ImportOwner):
    return service.list_imports(owner)


@router.get("/{import_id}")
def detail(import_id: str, owner: ImportOwner):
    with http_errors():
        row = service.get_import(import_id, owner)
        return {**row, "job": queue.get(row["job_id"], owner=owner)}


@router.delete("/{import_id}")
def delete_import(import_id: str, owner: ImportOwner):
    with http_errors():
        return service.delete_import(import_id, owner)
