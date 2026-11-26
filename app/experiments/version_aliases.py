"""계정별 버전 이름표. 공유 산출물과 버전 ID는 바꾸지 않는다."""
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from app.storage import db
from app.storage.models import VersionAlias, LabRun, ImportItem, RemoteImport


def default_alias(row: dict) -> str:
    subject = (row.get("question") or row.get("filename") or row.get("label") or "결과").removesuffix(".pdf")
    method = row.get("parser_label") or row.get("method_label") or row.get("method") or row.get("model")
    created = (row.get("created_at") or "")[5:16].replace("T", " ")
    return " · ".join(str(part) for part in (subject[:24], method and method[:20], created, row["record_id"][-6:]) if part)[:120]


def attach(rows: list[dict], owner: str, stage: str) -> list[dict]:
    imported={}
    ids=[row['record_id'] for row in rows]
    if ids:
        for source in db.rows(select(ImportItem.kind,ImportItem.target_id,RemoteImport.owner,RemoteImport.manifest['source'].label('source'))
            .join(RemoteImport,RemoteImport.import_id==ImportItem.import_id)
            .where(ImportItem.target_id.in_(ids),RemoteImport.status=='done').order_by(RemoteImport.created_at.desc())):
            key=(source['kind'],source['target_id'])
            if key not in imported:
                origin=source['source']
                imported[key]={'device':origin['device'],'uploader':source['owner'],'git_sha':origin.get('git_sha')}
    def origin(row):
        kind='index' if row['kind']=='index' else 'output' if row['kind']=='work' else 'artifact' if row['kind']=='archive' and stage=='pdf' else 'run' if row['kind']=='archive' else {'pdf':'parsing','search':'search'}.get(stage,stage)
        return imported.get((kind,row['record_id']))
    purposes={row["record_id"]:row["purpose"] for row in db.rows(select(LabRun.record_id,LabRun.purpose).where(LabRun.stage==("retrieval" if stage=="search" else stage)))}
    aliases = {(row["kind"], row["record_id"], row["document"]): row["alias"]
               for row in db.rows(select(VersionAlias).where(VersionAlias.owner == owner, VersionAlias.stage == stage))}
    def named(row):
        return aliases.get((row["kind"], row["record_id"], row["filename"] if stage == "pdf" else ""))
    return [{**row, 'provenance':origin(row), "purpose":purposes.get(row["record_id"]), "alias": named(row) or default_alias(row), "alias_set": bool(named(row))}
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
