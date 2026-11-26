"""Browser-facing local proxy. The browser never receives the saved remote key."""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import NoResultFound

from app.api.deps import OpenAIKey, Owner, http_errors, browser_session_only
from app.api.http import read_body
from app.remote_sync.schema import Manifest, json_loads
from app.remote_sync import client, rescore, service
from app.remote_sync.bundle import export_bundle
from app.schemas.models import utcnow
from app.storage import db
from app.storage.models import RemotePush

router = APIRouter(prefix="/remote-sync")


@router.get('/identity')
def key_identity(request: Request, response: Response):
    from app.api.auth import api_key_user
    from app.storage import api_keys, team_members
    owner=api_key_user(request)
    if not owner:raise HTTPException(401,'원격 개인 API 키로 확인해 주세요.',headers={'WWW-Authenticate':'Bearer'})
    info=api_keys.info(owner)
    if not info.get('exists') or info.get('expired'):raise HTTPException(401,'개인 키를 다시 발급해 주세요.')
    response.headers['Cache-Control']='no-store'
    return {'connected':True,'nickname':team_members.profile(owner)['display_name'],'expires_at':info['expires_at']}


@router.post('/connection-test',dependencies=[Depends(browser_session_only)])
def test_connection(owner: Owner):
    with http_errors():
        remote=client.connection(owner)
        result=remote.request('GET','/remote-sync/identity')
        if not isinstance(result,dict) or result.get('connected') is not True or not isinstance(result.get('nickname'),str) or not isinstance(result.get('expires_at'),str):
            raise ValueError('연결 확인 응답이 없어요. 원격 서버의 앱 버전을 확인해 주세요.')
        return {'connected':True,'nickname':result['nickname'][:100],'expires_at':result['expires_at'],'remote_url':remote.url}


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=1000)
    key: str = Field(max_length=512, repr=False)
    device: str = Field(min_length=1, max_length=120)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[str] = Field(min_length=1, max_length=100)


@router.get("/settings")
def settings(owner: Owner, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return client.settings(owner)


@router.put("/settings", dependencies=[Depends(browser_session_only)])
async def save(request: Request, owner: Owner):
    raw = await read_body(request, 4096)
    try:
        if raw is None:
            raise ValueError
        req = Connection.model_validate(json_loads(raw))
    except ValueError:
        # Never include Pydantic's raw input (the API key) in a validation response.
        raise HTTPException(422, "원격 주소·장비 이름·개인 API 키를 확인해 주세요.") from None
    with http_errors():
        return client.save(owner, req.url, req.device, req.key)


@router.delete("/settings", dependencies=[Depends(browser_session_only)])
def remove(owner: Owner):
    client.remove(owner)
    return {"configured": False}


def owned_push(push_id, owner):
    row = db.row(select(RemotePush).where(RemotePush.push_id == push_id, RemotePush.owner == owner))
    if not row:
        raise NoResultFound("올리기 요청을 찾을 수 없습니다.")
    return row


@router.post("/check")
def check(req: Selection, owner: Owner):
    with http_errors():
        remote = client.connection(owner)
        push_id = service.new_id("push")
        path = service.staging_dir() / f"{push_id}.zip"
        try:
            config = client.settings(owner)
            manifest = export_bundle(req.items, owner, path, config["device"])
            result = remote.check(manifest)
            db.add(RemotePush(push_id=push_id, owner=owner, created_at=utcnow().isoformat(), url=remote.url,
                              manifest=manifest.model_dump()))
            # Expired/unconfirmed snapshots are never retained indefinitely.
            cutoff = (utcnow() - timedelta(days=1)).isoformat()
            for row in db.rows(select(RemotePush.push_id).where(RemotePush.created_at < cutoff)):
                (service.staging_dir() / f"{row['push_id']}.zip").unlink(missing_ok=True)
            return {**result, "push_id": push_id, 'result_link':result_link(remote.url,result.get('skip',[]),req.items)}
        except BaseException:
            path.unlink(missing_ok=True)
            raise


@router.post("/pushes/{push_id}", status_code=202)
def push(push_id: str, owner: Owner):
    with http_errors():
        row = owned_push(push_id, owner)
        if row["import_id"]:
            return {"import_id": row["import_id"], "job_id": row["job_id"], "push_id": push_id}
        remote = client.connection(owner)
        if remote.url != row["url"]:
            raise ValueError("원격 주소가 바뀌었어요. 다시 점검해 주세요.")
        path = service.staging_dir() / f"{push_id}.zip"
        if not path.is_file():
            raise ValueError("점검한 묶음이 만료되었어요. 다시 점검해 주세요.")
        checked=remote.check(Manifest.model_validate(row['manifest']))
        if not checked.get('ok'):raise ValueError('원격에서 받을 수 없는 항목이 있어요. 다시 점검해 주세요.')
        if not checked.get('create'):raise ValueError('이미 원격에 모두 있어요. 다시 점검한 뒤 원격 결과를 열어 주세요.')
        result = remote.upload(path)
        db.execute(update(RemotePush).where(RemotePush.push_id == push_id).values(
            import_id=result["import_id"], job_id=result["job_id"]))
        path.unlink(missing_ok=True)
        return {**result, "push_id": push_id}


@router.get("/pushes/{push_id}")
def progress(push_id: str, owner: Owner):
    with http_errors():
        row = owned_push(push_id, owner)
        remote = client.connection(owner)
        if remote.url != row["url"]:
            raise ValueError("원격 주소가 바뀌었어요. 원래 주소를 다시 저장해 주세요.")
        if not row["import_id"]:
            raise ValueError("아직 업로드를 시작하지 않았어요.")
        result = remote.status(row["import_id"])
        link=result_link(row['url'],result.get('items',[])) if result.get('status')=='done' else None
        return {**result, "remote_url": row["url"], "result_link": link,
                "link": row["url"] + "/jobs?job=" + row["job_id"]}


def result_link(url,items,selection=()):
    destinations={'experiment':('experiments','exp',None),'index':('embedding','version','index'),
                  'embedding':('embedding','version','version'),'chunking':('chunking','version','version'),
                  'parsing':('pdf','version','version'),'work':('rag-work','work',None),'run':('traces',None,None)}
    requested={item.partition(':')[2] for item in selection}
    for item in sorted(items,key=lambda item:(item.get('original_id') not in requested,list(destinations).index(item['kind']) if item.get('kind') in destinations else 99)):
        if item.get('kind') in destinations and item.get('target_id'):
            screen,param,kind=destinations[item['kind']]
            query={param:item['target_id']} if param else {}
            if kind:query['kind']=kind
            return url+'/'+screen+('?' + urlencode(query) if query else '')
    return url+'/jobs'


@router.get("/provenance")
def provenance(kind: str, record_id: str, owner: Owner):
    return service.provenance(kind, record_id, owner)


@router.post("/rescore/{experiment_id}", status_code=202)
def re_evaluate(experiment_id: str, owner: Owner, key: OpenAIKey):
    with http_errors():
        return rescore.enqueue(experiment_id, owner, key)
