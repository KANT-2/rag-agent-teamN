"""계정별 버전 이름표. 공유 산출물과 버전 ID는 바꾸지 않는다."""
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from app.storage import db
from app.storage.models import VersionAlias


def attach(rows: list[dict], owner: str, stage: str) -> list[dict]:
    aliases = {(row["kind"], row["record_id"], row["document"]): row["alias"]
               for row in db.rows(select(VersionAlias).where(VersionAlias.owner == owner, VersionAlias.stage == stage))}
    return [{**row, "alias": aliases.get((row["kind"], row["record_id"], row["filename"] if stage == "pdf" else ""), "")}
            for row in rows]


def save(owner: str, stage: str, record: dict, alias: str) -> dict:
    values = {"owner": owner, "stage": stage, "kind": record["kind"], "record_id": record["record_id"],
              "document": record["filename"] if stage == "pdf" else ""}
    with db.transaction():
        if alias:
            statement = insert(VersionAlias).values(**values, alias=alias)
            db.execute(statement.on_conflict_do_update(
                index_elements=[VersionAlias.owner, VersionAlias.stage, VersionAlias.kind, VersionAlias.record_id,
                                VersionAlias.document], set_={"alias": alias}))
        else:
            db.execute(delete(VersionAlias).filter_by(**values))
    return {**record, "alias": alias}
