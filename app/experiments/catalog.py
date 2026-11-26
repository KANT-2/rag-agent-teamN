"""데이터 화면의 버전 목록(파싱·청킹·임베딩·검색)이 함께 쓰는 거르기·쪽 나누기.

목록 한 줄은 작업 큐(jobs)·단계별 작업 결과(SQL)와 공유 인덱스 보관본(산출물·manifest 를 읽어 만든 값)을 합친 것이고,
검색어는 연산자 이름표처럼 Python 에서 붙인 값에도 걸린다. 그래서 합친 뒤 여기서 한 번에 거른다.
"""
from __future__ import annotations

from sqlalchemy import select
from app.storage import db
from app.storage.models import ImportItem, Job, LabRun, RemoteImport
from app.workers.queue import DATA_VERSION

from collections.abc import Callable, Iterable
from datetime import datetime, timezone

from app import operators
from sqlalchemy.exc import NoResultFound
from app.storage.status import ACTIVE, JobStatus

Row = dict


def utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def operator_label(slot: str, name: str) -> str:
    """연산자의 화면 이름 (등록되지 않은 이름이면 그대로)."""
    try:
        return operators.get(slot, name).label
    except NoResultFound:
        return name


def newest_first(rows: list[Row]) -> list[Row]:
    return sorted(rows, key=lambda row: (row["created_at"] or "", row["record_id"]), reverse=True)


def page(rows: list[Row], *, offset: int, limit: int, search: str = "", status: JobStatus | None = None,
         created_after: datetime | None = None, created_before: datetime | None = None,
         searchable: Callable[[Row], Iterable[str | None]], group_stage: str | None = None, keep: Callable[[Row], bool] = lambda row: True) -> dict:
    """rows 를 거른 한 쪽. search 는 searchable(row) 값들에서 대소문자 없이 찾고, 생성 기간은 [after, before) 이다.
    active: 거르기 전 목록에 아직 끝나지 않은 작업이 있는지 (화면이 진행 상황을 다시 불러올지 정한다)."""
    after = utc(created_after) if created_after else None
    before = utc(created_before) if created_before else None
    if after and before and after >= before:
        raise ValueError("생성 기간의 시작일과 종료일을 확인하세요.")
    query = search.strip().casefold()
    from app.storage import team_members
    names={row['account']:row['display_name'] for row in team_members.members('')}


    def matches(row: Row) -> bool:
        if not keep(row) or (status and row["status"] != status):
            return False
        if query and not any(query in value.casefold() for value in (row.get("alias"), row.get("created_by"), names.get(row.get("created_by")), *searchable(row)) if value):
            return False
        if after or before:
            if not row["created_at"]:
                return False
            created = utc(datetime.fromisoformat(row["created_at"]))
            if (after and created < after) or (before and created >= before):
                return False
        return True

    records = [row for row in rows if matches(row)]
    record_total=len(records)
    if group_stage:
        groups={}
        for row in records:
            groups.setdefault(group_key(row,group_stage),[]).append(row)
        records=[{**items[0],'members':items,'group_count':len(items)} for items in groups.values()]
    return {"record_total":record_total,"records": records[offset:offset + limit], "total": len(records),
            "active": any(row["status"] in ACTIVE for row in rows)}


def version_jobs(stage: str, owner: str, record_id: str | None = None) -> list[dict]:
    """버전 목록용 요청·저장 메타데이터. 결과 본문과 자격 증명은 조회하지 않는다."""
    statement = select(Job.job_id, Job.payload, Job.created_at, Job.owner.label("created_by"), Job.status, Job.progress, Job.error,
                       LabRun.label, LabRun.inputs).outerjoin(LabRun,
        (LabRun.record_id == Job.job_id) & (LabRun.owner == Job.owner) & (LabRun.stage == Job.stage)).where(
            Job.kind == DATA_VERSION, Job.stage == stage)
    if record_id is not None:
        statement = statement.where(Job.job_id == record_id)
    rows = db.rows(statement)
    imported = select(LabRun.record_id, LabRun.owner, LabRun.label, LabRun.inputs, LabRun.created_at).join(ImportItem, ImportItem.target_id == LabRun.record_id).join(
        RemoteImport, RemoteImport.import_id == ImportItem.import_id).where(LabRun.stage == stage, RemoteImport.status == "done", ~select(Job.job_id).where(
            Job.job_id == LabRun.record_id).exists())
    if record_id is not None:
        imported = imported.where(LabRun.record_id == record_id)
    seen = set()
    for row in db.rows(imported):
        if row["record_id"] in seen:
            continue
        seen.add(row["record_id"])
        inputs = row["inputs"]
        settings = inputs.get("settings") or {}
        rows.append({"job_id": row["record_id"], "created_at": row["created_at"], "created_by": row["owner"],
            "status": "done", "progress": None, "error": None, "label": row["label"], "inputs": inputs,
            "payload": {**settings, "source": (inputs.get("parents") or [None])[0], "filename": row["label"],
                        "parse": settings.get("parse")}})
    return rows


def group_key(row,stage):
    import json
    if stage=='pdf': value=row.get('filename')
    elif stage=='search': value=row.get('run_group') or f"{row['kind']}:{row['record_id']}"
    else: value=[row.get('sources') or row.get('source'),row.get('chunking') if stage=='chunking' else row.get('embed'),row.get('level')]
    return json.dumps(value,sort_keys=True,ensure_ascii=False)
