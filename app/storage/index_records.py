"""인덱스 버전과 같은 설정의 최신 빌드 기록."""
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert
from app.schemas.models import IndexVersion
from app.storage import access, db
from app.storage.models import IndexVersionRecord as Index, IndexBuildHead
from app.identity import with_names


def get_index_row(index_version: str) -> dict | None:
    return db.row(select(Index).where(Index.index_version == index_version))


def latest_index_version(build_key: str) -> str:
    return db.scalar(select(IndexBuildHead.index_version).where(IndexBuildHead.build_key == build_key)) or build_key


def list_indexes(status: str | None = "ready") -> list[dict]:
    statement = select(Index).where(Index.work_id.is_(None))
    if status:
        statement = statement.where(Index.status == status)
    return [with_names(record) for record in db.rows(statement.order_by(Index.created_at.desc()))]


def index_is_visible(index_version: str, owner: str) -> bool:
    return db.scalar(select(Index.index_version).where(Index.index_version == index_version,
                                                     access.work_visible(Index.work_id, owner))) is not None


def insert_building(meta: IndexVersion, work_id: str | None) -> None:
    db.add(Index(index_version=meta.index_version, created_at=meta.created_at.isoformat(), created_by=meta.created_by,
                 dataset_version=meta.dataset_version, pipeline=meta.pipeline, status=meta.status,
                 trace_id=meta.trace_id, git_commit_sha=meta.git_commit_sha, work_id=work_id))


def delete_index_row(index_version: str) -> None:
    db.execute(delete(Index).where(Index.index_version == index_version))


def mark_failed(index_version: str, error: str) -> None:
    db.execute(update(Index).where(Index.index_version == index_version).values(status="failed", error=error))


def mark_ready(index_version: str, chunk_count: int, embedding_dim: int, build_key: str) -> None:
    with db.transaction():
        db.execute(update(Index).where(Index.index_version == index_version).values(
            status="ready", chunk_count=chunk_count, embedding_dim=embedding_dim))
        statement = insert(IndexBuildHead).values(build_key=build_key, index_version=index_version)
        db.execute(statement.on_conflict_do_update(index_elements=[IndexBuildHead.build_key],
                                                  set_={"index_version": statement.excluded.index_version}))
