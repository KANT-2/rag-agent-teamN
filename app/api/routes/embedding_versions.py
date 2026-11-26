"""Saved document embeddings and their recorded chunk and vector results."""
from datetime import datetime

from fastapi import APIRouter, Query

from app.api.deps import Owner, http_errors
from app.experiments import embedding_catalog
from app.experiments.data_versions import EmbedVersion, VersionRef
from app.storage.status import JobStatus

router = APIRouter(prefix="/data/versions/embedding")


@router.get("")
def embedding_versions(owner: Owner, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                       search: str = Query("", max_length=240), grouped: bool = False, model: str | None = None,
                       status: JobStatus | None = None, free_only: bool = False,
                       created_after: datetime | None = None, created_before: datetime | None = None) -> dict:
    with http_errors():
        return embedding_catalog.list_versions(owner, offset=offset, limit=limit, search=search, grouped=grouped, model=model,
                                               status=status, free_only=free_only, created_after=created_after,
                                               created_before=created_before)


@router.post("/matches")
def matching_embeddings(req: EmbedVersion, owner: Owner) -> dict:
    with http_errors():
        return embedding_catalog.same_settings(req, owner)


@router.get("/result")
def embedding_result(kind: embedding_catalog.EmbeddingKind, record_id: str, owner: Owner,
                     offset: int = Query(0, ge=0), limit: int = Query(12, ge=1, le=50),
                     vector_row: int | None = Query(None, ge=0)) -> dict:
    with http_errors():
        return embedding_catalog.result(owner, VersionRef(kind=kind, record_id=record_id), offset, limit, vector_row)
