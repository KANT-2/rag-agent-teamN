"""Outgoing authenticated HTTP. Redirects and proxy inheritance are disabled."""
from __future__ import annotations

from pathlib import Path

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from app.api.http import secure_url
from app.remote_sync.schema import Manifest
from app.storage import credentials, db
from app.storage.models import RemoteLab


class RemoteError(ValueError):
    pass


def validate_url(url: str) -> str:
    url = url.rstrip("/")
    try:
        parts = secure_url(url)
        if parts is None or parts.path not in {"", "/"} or parts.port == 0:
            raise ValueError
    except ValueError:
        raise ValueError("원격 주소는 HTTPS 주소로 입력하세요 (내 컴퓨터는 http://localhost:포트도 가능해요).") from None
    return url


def settings(owner):
    row = db.row(select(RemoteLab).where(RemoteLab.owner == owner))
    return {"url": row["url"], "device": row["device"], "configured": True} if row else {"url": "", "device": "", "configured": False}


def save(owner, url, device, key):
    url = validate_url(url)
    if not credentials.valid_api_key(key) or not key.startswith("rlab_"):
        raise ValueError("원격 실험실에서 발급한 rlab_ 개인 API 키를 입력하세요.")
    statement = insert(RemoteLab).values(owner=owner, url=url, device=device,
                                       credential=credentials.seal(owner + "\0" + key))
    db.execute(statement.on_conflict_do_update(index_elements=[RemoteLab.owner],
        set_={c: getattr(statement.excluded, c) for c in ("url", "device", "credential")}))
    return settings(owner)


def remove(owner):
    db.execute(delete(RemoteLab).where(RemoteLab.owner == owner))


def connection(owner):
    row = db.row(select(RemoteLab).where(RemoteLab.owner == owner))
    if row is None:
        raise ValueError("설정에서 원격 실험실 주소와 개인 API 키를 먼저 저장해 주세요.")
    subject, _, key = (credentials.unseal(row["credential"]) or "").partition("\0")
    if subject != owner or not credentials.valid_api_key(key):
        raise ValueError("저장된 원격 키를 읽을 수 없어요. 설정에서 다시 저장해 주세요.")
    return RemoteClient(row["url"], key)


class RemoteClient:
    def __init__(self, url: str, key: str):
        self.url = validate_url(url)
        if not credentials.valid_api_key(key) or not key.startswith("rlab_"):
            raise ValueError("RAG_REMOTE_API_KEY에 원격 개인 API 키를 지정하세요.")
        self._key = key

    def request(self, method, path, **kwargs):
        try:
            with httpx.Client(timeout=httpx.Timeout(300, connect=15), follow_redirects=False, trust_env=False) as client:
                response = client.request(method, self.url + "/api" + path,
                    headers={"Authorization": "Bearer " + self._key, **kwargs.pop("headers", {})}, **kwargs)
        except httpx.HTTPError:
            raise RemoteError("원격 실험실에 연결하지 못했어요. 주소와 서버 상태를 확인해 주세요.") from None
        if response.status_code in {401, 403}:
            raise RemoteError("원격 개인 API 키가 만료되었거나 권한이 없어요. 새 키를 저장해 주세요.")
        if response.status_code >= 300:
            message = "원격 실험실이 요청을 받지 못했어요."
            try:
                detail = response.json().get("detail")
                if isinstance(detail, str):
                    message = detail[:2000].replace(self._key, "***")
            except ValueError:
                pass
            raise RemoteError(message)
        try:
            return self._redact(response.json())
        except ValueError:
            raise RemoteError("원격 실험실의 응답 형식을 확인하지 못했어요.") from None

    def _redact(self, value):
        if isinstance(value, str):
            return value.replace(self._key, "***")
        if isinstance(value, list):
            return [self._redact(v) for v in value]
        if isinstance(value, dict):
            return {k.replace(self._key, "***"): self._redact(v) for k, v in value.items()}
        return value

    def check(self, manifest: Manifest):
        return self.request("POST", "/imports/check", json=manifest.model_dump())

    def upload(self, path: Path):
        with path.open("rb") as stream:
            return self.request("POST", "/imports", content=stream,
                                headers={"Content-Type": "application/zip", "Content-Length": str(path.stat().st_size)})

    def status(self, import_id):
        from urllib.parse import quote
        return self.request("GET", "/imports/" + quote(import_id, safe=""))
