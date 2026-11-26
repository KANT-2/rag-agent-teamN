"""계정별 버전 이름표. 공유 산출물과 버전 ID는 바꾸지 않는다."""
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from app.storage import db
from app.storage.models import VersionAlias, LabRun


def default_alias(row: dict) -> str:
    subject = (row.get("question") or row.get("filename") or row.get("label") or "결과").removesuffix(".pdf")
    method = row.get("parser_label") or row.get("method_label") or row.get("method") or row.get("model")
    created = (row.get("created_at") or "")[5:16].replace("T", " ")
    return " · ".join(str(part) for part in (subject[:24], method and method[:20], created, row["record_id"][-6:]) if part)[:120]


def attach(rows: list[dict], owner: str, stage: str) -> list[dict]:
    purposes={row["record_id"]:row["purpose"] for row in db.rows(select(LabRun.record_id,LabRun.purpose).where(LabRun.owner==owner,LabRun.stage==("retrieval" if stage=="search" else stage)))}
    aliases = {(row["kind"], row["record_id"], row["document"]): row["alias"]
               for row in db.rows(select(VersionAlias).where(VersionAlias.owner == owner, VersionAlias.stage == stage))}
    return [{**row, "purpose":purposes.get(row["record_id"]), "alias": aliases.get((row["kind"], row["record_id"], row["filename"] if stage == "pdf" else "")) or default_alias(row)}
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
