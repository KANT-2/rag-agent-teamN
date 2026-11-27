"""연산자에 직접 넣은 큰 입력의 저장소 (input_blobs 테이블).

manual 파서·청커의 JSON 원문은 문서 전체 분량(수 MB)이다. 설정 안에 그대로 두면 설정이 복사되는 모든 곳
(작업 큐, 버전, 단계 작업, 인덱스, Trace 단계, 실험, 제출)에 원문이 중복 저장되고 화면 응답마다 실려 나간다.
그래서 원문은 SHA-256 으로 한 번만 저장하고, 설정에는 {sha256, chars} 참조만 남긴다. 같은 원문은 같은 참조가
되므로 설정 비교·config_hash·인덱스 재사용도 원문 대신 참조로 이루어진다. 원문은 연산자가 실행될 때만 읽는다.
"""
from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from hashlib import sha256
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from app.config import get_settings
from app.schemas.models import utcnow
from app.storage import db
from app.storage.models import InputBlob


class InputRef(BaseModel):
    """설정에 남기는 원문 참조."""
    model_config = ConfigDict(extra="forbid")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    chars: int = Field(ge=0)


def content_refs(value: Any) -> Iterator[dict]:
    """Yield each manual input reference in the configuration's traversal order."""
    if isinstance(value, dict):
        ref = value.get("content_ref")
        if isinstance(ref, dict):
            yield ref
        for child in value.values():
            yield from content_refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from content_refs(child)


def put(text: str) -> dict[str, Any]:
    """원문을 저장하고 참조를 돌려준다. 이미 있으면 다시 쓰지 않는다."""
    digest = sha256(text.encode("utf-8")).hexdigest()
    if db.scalar(select(InputBlob.sha256).where(InputBlob.sha256 == digest)) is None:
        db.execute_now(insert(InputBlob).values(sha256=digest, text=text, chars=len(text),
                                                created_at=utcnow().isoformat()).on_conflict_do_nothing())
    return {"sha256": digest, "chars": len(text)}


def get(ref: InputRef | dict[str, Any]) -> str:
    digest = ref.sha256 if isinstance(ref, InputRef) else ref["sha256"]
    return _read(str(get_settings().db_path), digest)


@lru_cache(maxsize=8)
def _read(db_path: str, digest: str) -> str:
    # 내용이 SHA-256 으로 정해지므로 바뀌지 않는다. DB 경로까지 키로 써서 테스트·다른 DB 와 섞이지 않게 한다.
    text = db.scalar(select(InputBlob.text).where(InputBlob.sha256 == digest))
    if text is None:
        raise ValueError(f"직접 입력 원문({digest[:12]}…)을 찾을 수 없습니다. 원문을 다시 입력하세요.")
    return text


_validated: set[tuple[str, str, str]] = set()


def validate(ref: InputRef, model: type[BaseModel]) -> None:
    """참조한 원문이 model 형식인지 확인한다. 같은 원문·형식은 프로세스에서 한 번만 검사한다."""
    key = (str(get_settings().db_path), ref.sha256, model.__qualname__)
    if key in _validated:
        return
    model.model_validate_json(get(ref))
    _validated.add(key)


def externalize(step: dict[str, Any]) -> dict[str, Any]:
    """{"op": "manual", "params": {"content": 원문, …}} → 원문을 저장하고 params.content_ref 로 바꾼 설정.
    직접 입력 원문이 없으면 그대로 돌려준다."""
    params = step.get("params")
    content = params.get("content") if isinstance(params, dict) else None
    if step.get("op") != "manual" or not isinstance(content, str) or not content.strip():
        return step
    rest = {key: value for key, value in params.items() if key != "content"}
    return {**step, "params": {**rest, "content_ref": put(content)}}
