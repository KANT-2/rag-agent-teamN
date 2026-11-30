"""Experiment records read from the team git repository. Agents sync and read with a personal key;
people read, compare, reproduce and pin in the browser."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pathlib import Path
from pydantic import BaseModel, Field

from app.api.deps import OpenAIKey, Owner, browser_access, browser_session_only, http_errors, public_record_reading
from app.records import store
from app.records.document_views import original_file
from app.records.execution import RunRequest


_PUBLISHED_READS = {
    "list_records", "summary", "datasets", "settings_schema", "compare", "detail",
    "rows", "record_view", "record_content", "text", "vectors", "vector_projection",
    "manifest", "download", "original", "shared_asset", "reproduction_plan", "original_page_image",
}


def record_access(request: Request) -> None:
    """게시한 자료는 공개 열람 모드에서 읽을 수 있다. 작업과 관리는 세션 권한을 따른다."""
    if public_record_reading() and request.method in {"GET", "HEAD"} and request.scope["route"].name in _PUBLISHED_READS:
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
                 category: str | None = None, sort: str = "recent", scope: str = "all", compact: bool = False,
                 limit: Annotated[int, Query(ge=1, le=store.LIST_LIMIT)] = 50,
                 offset: Annotated[int, Query(ge=0)] = 0):
    return store.list_records(dataset=dataset, owner=owner, agent=agent, reproduction=reproduction, pinned=pinned,
                              query=q, branch=branch, include_reproductions=include_reproductions,
                              limit=limit, offset=offset, category=category, sort=sort, scope=scope, compact=compact)


@router.get("/summary")
def summary():
    return store.summary()


@router.get("/datasets")
def datasets():
    return store.datasets()


@router.get("/settings-schema")
def settings_schema():
    from app.records.settings_views import schema
    return schema()


@router.get("/compare")
def compare(a: str, b: str, offset: Annotated[int, Query(ge=0)] = 0,
            limit: Annotated[int | None, Query(ge=1,le=100)] = None, q: str = '',
            summary_only: bool = False, questions_only: bool = False, include_judgements: bool = False, answer_transition: str = ""):
    with http_errors():
        return store.compare(a,b,offset=offset,limit=limit,query=q,summary_only=summary_only,questions_only=questions_only,
                             include_judgements=include_judgements, answer_transition=answer_transition)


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
def record_content(record_id: str, view: str, path: str = "", q: str = "", document: str = "", node: str = "",
                   page: Annotated[int, Query(ge=1)] = 1, pdf_page: Annotated[int | None, Query(ge=1)] = None,
                   question_id: str = "", repeat: Annotated[int, Query(ge=0)] = 0,
                   baseline: str = "", facet: str = "", value: str = "", basis: str = "gold",
                   run_index: Annotated[int, Query(ge=0)] = 0, collection: str = "", group: str = "", change: str = "",
                   level: str = "", complete: bool = False, summary_only: bool = False, include_catalog: bool = True,
                   offset: Annotated[int, Query(ge=0)] = 0,
                   limit: Annotated[int, Query(ge=1, le=50)] = 20):
    from app.records import presentation
    with http_errors():
        return presentation.content(record_id, view, path=path, offset=offset, limit=limit,
                                    query=q, document=document, page=page, pdf_page=pdf_page, level=level, complete=complete,
                                    summary_only=summary_only, node=node, include_catalog=include_catalog,
                                    run_index=run_index, collection=collection, group=group, change=change,
                                    question_id=question_id, repeat=repeat, baseline=baseline, facet=facet, value=value, basis=basis)


@router.get("/{record_id}/text")
def text(record_id: str, path: str):
    with http_errors():
        return store.read_text(record_id, path)


@router.get("/{record_id}/vectors")
def vectors(record_id: str, path: str = "index/vectors.npy",
            offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=20)] = 20):
    with http_errors():
        return store.vector_rows(record_id, path, offset, limit)


@router.get("/{record_id}/vector-projection")
def vector_projection(record_id: str, path: str = "index/vectors.npy", compact: bool = False, preview: bool = False):
    from app.records.vector_projection import project
    with http_errors():
        return project(record_id, path, compact=compact, preview=preview)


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
def reproduce(record_id: str, owner: Owner, key: OpenAIKey, body: ReproduceRequest | None = None):
    from app.records import reproduce as reproducing
    with http_errors():
        return reproducing.request(record_id, owner, body.tolerance if body else None, key=key)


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
    with http_errors():
        _, target = original_file(record_id, document)
        return FileResponse(target, media_type='application/pdf', filename=document, content_disposition_type='inline',
                            headers={'Cache-Control':'private, max-age=3600'})


@router.get('/{record_id}/assets/{kind}/{name}')
def shared_asset(record_id: str, kind: str, name: str):
    from app.replays.store import graph, asset_bytes
    from app.replays.export import references
    from app.replays.assets import Ref
    from app.records import gitrepo
    from sqlalchemy.exc import NoResultFound
    with http_errors():
        record=store.get_record(record_id)
        replay=graph(record) or {}
        ref=next((ref for ref in references(replay) if ref['kind']==kind and ref['id']+'.'+ref['ext']==name),None)
        if ref is None:raise NoResultFound('이 replay가 참조하는 자산이 아닙니다.')
        parsed=Ref.model_validate(ref)
        target=store.blob_path(parsed.id)
        if not target.exists():
            repo=gitrepo.mirror()
            blob=gitrepo.text(['rev-parse',record['git_commit']+':'+parsed.path],repo).strip()
            target=store._cache(parsed.id,asset_bytes(repo,record_id,ref,blob))
        return FileResponse(target,filename=name,media_type='application/octet-stream')


@router.get('/{record_id}/reproduction-plan')
def reproduction_plan(record_id: str, request: Request):
    from app.submission.selection import code_issue
    from app.config import PipelineConfig
    from app.records.schema import Manifest
    from app.replays.store import graph
    with http_errors():
        record=store.get_record(record_id)
        current=getattr(request.app.state,'submission_commit_sha',None)
        issue=None
        requires_openai=None
        manifest=Manifest.model_validate(record['manifest'])
        if not manifest.runnable or not manifest.code.commit or record.get('reproduction_of'):
            issue={'code':'not_runnable','message':'실행 설정과 질문셋을 갖춘 평가 실험이 아닙니다.'}
        else:
            try:
                cfg=PipelineConfig.from_yaml_str(store.config_text(record_id))
                from app.records.execution_keys import requires_openai as needs_openai
                requires_openai=needs_openai(cfg, manifest.generate, prebuilt=bool(graph(record)))
                if cfg.config_hash() != record.get('config_hash'):
                    issue={'code':'configuration','message':'저장된 실행 설정이 기록의 설정 ID와 다릅니다.'}
            except ValueError:
                issue={'code':'configuration','message':'현재 서버가 기록의 연산자 설정을 읽지 못합니다. 기록의 코드 버전이 필요합니다.'}
            replay=graph(record)
            if not issue and replay:
                required={'index/'+name for name in ('index_version.json','chunks.jsonl','repr.jsonl',
                    'vector_manifest.jsonl','vectors.npy','docs.jsonl','manifest.json')}
                if not replay.get('vector') or not replay.get('chuck') or required - record['manifest']['files'].keys():
                    issue={'code':'cache_assets','message':'재현에 필요한 청크·벡터 캐시 파일이 기록에 없습니다.'}
                else:issue=code_issue(record,current)
        return {'ready':issue is None,'issue':issue,'record_commit':record['commit_sha'],'server_commit':current,
                'requires_openai':requires_openai}


@router.get('/{record_id}/page-image')
def original_page_image(record_id: str, document: str, page: Annotated[int, Query(ge=1)] = 1):
    """Render the committed PDF page verbatim for side-by-side comparisons, including mobile browsers."""
    import os
    import tempfile
    import pymupdf
    with http_errors():
        metadata, pdf = original_file(record_id, document)
        if page>metadata['pages']:raise ValueError('문서의 마지막 페이지를 넘었습니다.')
        target=store.store_dir()/'page_previews'/metadata['asset_id']/f'{page}-2x.png'
        if not target.exists():
            with pymupdf.open(pdf) as source:
                if page>len(source):raise ValueError('문서의 마지막 페이지를 넘었습니다.')
                data=source[page-1].get_pixmap(matrix=pymupdf.Matrix(2,2),alpha=False).tobytes('png')
            target.parent.mkdir(parents=True,exist_ok=True)
            # Multiple document comparisons can request the same page at once.
            # Each request needs its own temporary file before the atomic replace.
            temporary=None
            try:
                with tempfile.NamedTemporaryFile(dir=target.parent,prefix='.'+target.name+'.',suffix='.part',delete=False) as stream:
                    temporary=Path(stream.name)
                    stream.write(data)
                os.replace(temporary,target)
            finally:
                if temporary is not None:temporary.unlink(missing_ok=True)
        return FileResponse(target,media_type='image/png',headers={'Cache-Control':'private, max-age=3600'})
