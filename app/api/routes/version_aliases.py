"""현재 계정에서 볼 수 있는 데이터 버전의 별칭."""
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import NoResultFound

from app.api.deps import Owner, http_errors
from app.experiments import chunk_catalog, embedding_catalog, pdf_catalog, search_catalog, version_aliases

router = APIRouter(prefix="/data/versions")


class AliasRequest(BaseModel):
    kind: str = Field(min_length=1, max_length=32)
    record_id: str = Field(min_length=1, max_length=1024)
    filename: str | None = Field(default=None, max_length=1024)
    alias: str = Field(max_length=120)

    @field_validator("alias")
    @classmethod
    def clean_alias(cls, value: str) -> str:
        value = value.strip()
        if any(ord(char) < 32 for char in value):
            raise ValueError("별칭은 한 줄로 입력하세요.")
        return value


@router.put("/{stage}/alias")
def set_alias(stage: Literal["pdf", "chunking", "embedding", "search"], req: AliasRequest, owner: Owner) -> dict:
    with http_errors():
        catalog = {"pdf": pdf_catalog, "chunking": chunk_catalog,
                   "embedding": embedding_catalog, "search": search_catalog}[stage]
        record = next((row for row in catalog.catalog_records(owner)
                       if row["kind"] == req.kind and row["record_id"] == req.record_id
                       and (stage != "pdf" or row["filename"] == req.filename)), None)
        if record is None:
            raise NoResultFound("별칭을 지정할 버전을 찾을 수 없습니다.")
        return version_aliases.save(owner, stage, record, req.alias)
