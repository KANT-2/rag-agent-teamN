"""작업 기록(rag_work)과 단계 설정, 바꾸지 않는 단계 결과(rag_work_outputs) 읽기."""
from __future__ import annotations

from sqlalchemy import or_, select, update
from app.storage import team_members
from app.storage.models import Job, RagWork, WorkOutput

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.config import baseline_config
from sqlalchemy.exc import NoResultFound
from app.errors import Conflict
from app.observability.tracer import new_id
from app.pipeline import stages
from app.pipeline.document_catalog import document_info
from app.pipeline.offline import dataset_version, list_pdfs
from app.pipeline.work_steps import source_pdf
from app.schemas.models import utcnow
from app.storage import db
from app.storage.status import ACTIVE
from app.workers import queue

QuestionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


class WorkRequest(BaseModel):
    index_version: str | None = None  # 홈에서 준비된 색인에 질문할 때
    source_file: str | None = None
    source_files: list[str] | None = None
    question: QuestionText | None = None
    name: Title = ""


class WorkRename(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    previous_name: str | None = None


def rename(work_id: str, owner: str, req: WorkRename) -> dict:
    with db.transaction():
        work = get_record(work_id, owner)
        if work["name"] != req.name:
            if req.previous_name is not None and work["name"] != req.previous_name:
                raise Conflict("다른 곳에서 작업 이름을 바꿨어요. 새로고침 후 다시 시도해 주세요.")
            db.execute(update(RagWork).where(RagWork.work_id == work_id, RagWork.owner == owner)
                       .values(name=req.name, updated_at=utcnow().isoformat()))
    return {"work_id": work_id, "name": req.name}


class StageConfigRequest(BaseModel):
    revision: int = Field(ge=0)
    config: dict


class ComparisonRequest(BaseModel):
    revision: int = Field(ge=0)
    name: Title = ""


def require_stage(stage: str, allowed=None) -> None:
    if stage not in (stages.BY_KEY if allowed is None else allowed):
        raise NoResultFound("단계를 찾을 수 없습니다.")


def catalog() -> dict:
    base = baseline_config()
    return {"workflow": stages.templates(base), "config": base.model_dump(),
            "documents": [path.name for path in list_pdfs()],
            "document_info": [document_info(path) for path in list_pdfs()]}


def get_record(work_id: str, owner: str, *, shared: bool = False) -> dict:
    statement = select(RagWork).where(RagWork.work_id == work_id)
    if not shared:
        statement = statement.where(RagWork.owner == owner)
    record = db.row(statement)
    if record is None:
        raise NoResultFound("작업을 찾을 수 없습니다.")
    return record


def read_output(attempt_id: str, *, payload: bool = False) -> dict | None:
    columns = (WorkOutput,) if payload else (WorkOutput.attempt_id, WorkOutput.config, WorkOutput.summary, WorkOutput.trace_id)
    return db.row(select(*columns).where(WorkOutput.attempt_id == attempt_id))


def run_inputs(stage: str) -> tuple[str, ...]:
    """stage 를 실행하려면 먼저 있어야 하는 단계 결과."""
    return ("embed",) if stage == "generation" else stages.BY_KEY[stage].after


def invalidate(outputs: dict, stage: str) -> list[str]:
    """stage 를 다시 실행하면 쓸 수 없게 되는 뒤 단계 결과를 outputs 에서 지우고 그 목록을 돌려준다."""
    invalidated = [key for key in stages.downstream(stage) if key in outputs]
    for key in invalidated:
        del outputs[key]
    return invalidated


def overview(work: dict) -> dict:
    outputs = work["state"]["outputs"]
    result = {key: work[key] for key in ("work_id", "name", "source_file", "question", "updated_at", "revision")}
    result.update(
        created_by=work["owner"],
        can_edit=True,
        source_files=work["state"]["source_files"],
        completed=list(outputs),
        configured=work["state"].get("configured", []),
        ready=[s.key for s in stages.WORKFLOW if all(dep in outputs for dep in run_inputs(s.key))],
        next_stage=next((key for key in stages.BY_KEY if key not in outputs), None),
        comparison={key: work["comparison"][key] for key in ("name", "work_id")} if work["comparison"] else None,
        job=queue.latest_for_work(work["work_id"]),
    )
    return result


def list_work(owner: str, search: str = "") -> list[dict]:
    # 작업 행과 최근 작업(job)을 한 읽기 트랜잭션(같은 스냅샷)에서 읽는다. 따로 읽으면 그 사이 워커가 끝났을 때
    # job 은 done 인데 completed 에는 그 단계가 없는 응답이 나간다.
    with db.session():
        statement = select(RagWork)
        if search.strip():
            pattern = f"%{search.strip()}%"
            query = search.strip().casefold()
            matching = [row["account"] for row in team_members.members(owner)
                        if query in row["display_name"].casefold()]
            statement = statement.where(or_(RagWork.name.like(pattern), RagWork.owner.like(pattern),
                RagWork.source_file.like(pattern), RagWork.state["source_files"].as_string().like(pattern), RagWork.owner.in_(matching)))
        return [{**overview(work), "can_edit": work["owner"] == owner} for work in db.rows(statement
                                                  .order_by(RagWork.updated_at.desc()).limit(100))]


def get_work(work_id: str, owner: str) -> dict:
    with db.session():  # list_work 와 같은 이유로 한 스냅샷에서 읽는다
        work = get_record(work_id, owner, shared=True)
        return {**overview(work), "can_edit": work["owner"] == owner}


def get_work_pdf(work_id: str, owner: str, filename: str | None = None) -> Path:
    return source_pdf(get_record(work_id, owner, shared=True), filename)


def _insert(owner: str, name: str, source_file: str, source_version: str, question: str,
            state: dict, comparison: dict | None = None) -> dict:
    work_id, created = new_id("work"), utcnow().isoformat()
    db.add(RagWork(work_id=work_id, owner=owner, name=name, source_file=source_file, source_version=source_version,
                   question=question, created_at=created, updated_at=created, state=state, comparison=comparison))
    return get_work(work_id, owner)


def create(req: WorkRequest, owner: str) -> dict:
    names = req.source_files if req.source_files is not None else [req.source_file] if req.source_file else [path.name for path in list_pdfs()]
    filenames = list(dict.fromkeys(names))
    if not filenames:
        raise ValueError("PDF를 한 개 이상 선택하세요.")
    available = {path.name: path for path in list_pdfs()}
    missing = [name for name in filenames if name not in available]
    if missing:
        raise NoResultFound("선택한 PDF를 찾을 수 없습니다.")
    base = baseline_config()
    state = {"configs": {item["key"]: item["config"] for item in stages.templates(base)},
             "outputs": {}, "base": base.model_dump(), "source_files": filenames}
    question = req.question or ""
    default_name = filenames[0] if len(filenames) == 1 else f"{filenames[0]} 외 {len(filenames) - 1}개"
    return _insert(owner, req.name or question[:100] or default_name, filenames[0],
                   dataset_version([available[name] for name in filenames]), question, state)


def check_revision(work: dict, revision: int) -> None:
    if work["revision"] != revision:
        raise Conflict("다른 탭에서 작업이 바뀌었습니다. 새로고침 후 다시 실행하세요.")


def compare(work_id: str, owner: str, req: ComparisonRequest) -> dict:
    work = get_record(work_id, owner, shared=True)
    check_revision(work, req.revision)
    baseline = {"work_id": work_id, "name": work["name"], "question": work["question"], "outputs": work["state"]["outputs"],
                "revision": work["revision"]}
    return _insert(owner, req.name or f"{work['name'][:110]} · 비교 B", work["source_file"],
                   work["source_version"], work["question"], work["state"], baseline if work["state"]["outputs"] else None)


def stage_config(work_id: str, owner: str, stage: str) -> dict:
    require_stage(stage)
    work = get_record(work_id, owner, shared=True)
    return {"revision": work["revision"], "config": work["state"]["configs"][stage]}


def apply_stage_config(work_id: str, owner: str, stage: str, req: StageConfigRequest) -> dict:
    get_record(work_id, owner)
    require_stage(stage)
    config = stages.normalize(stage, req.config)
    with db.operation_lock("rag_work", work_id) as acquired:
        if not acquired:
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.")
        with db.transaction():
            work = get_record(work_id, owner)
            check_revision(work, req.revision)
            if db.scalar(select(Job.job_id).where(Job.work_id == work_id, Job.status.in_(ACTIVE)).limit(1)):
                raise Conflict("실행 중인 작업의 설정은 변경할 수 없습니다.")
            state = work["state"]
            changed = state["configs"][stage] != config
            configured = state.setdefault("configured", [])
            if changed:
                state["configs"][stage] = config
                state["outputs"].pop(stage, None)
                invalidate(state["outputs"], stage)
            if changed or stage not in configured:
                state["configured"] = list(dict.fromkeys([*configured, stage]))
                work["updated_at"] = utcnow().isoformat()
                work["revision"] += 1
                db.execute(update(RagWork).where(RagWork.work_id == work_id).values(
                    revision=work["revision"], state=state, updated_at=work["updated_at"]))
    return overview(work)


def experiment_config(work_id: str, owner: str) -> dict:
    """Read a team's work settings as A, without creating another work copy."""
    from app.config import PipelineConfig
    work=get_record(work_id,owner,shared=True)
    configs=work['state']['configs']
    offline=stages.single_index_config(PipelineConfig.model_validate(work['state']['base']),parse=configs['parse'],chunking=configs['chunking'],embedder=configs['embed'])
    return stages.apply(offline,{key:value for key,value in configs.items() if key in stages.ONLINE})


def legacy_comparisons(owner: str) -> list[dict]:
    """Existing A/B works stay visible as immutable links, without migrations."""
    rows=db.rows(select(RagWork.work_id,RagWork.name,RagWork.owner,RagWork.updated_at,RagWork.comparison,RagWork.state).where(RagWork.comparison.is_not(None)).order_by(RagWork.updated_at.desc()))
    baselines={row['comparison']['work_id'] for row in rows if (row['comparison'] or {}).get('work_id')}
    states={row['work_id']:row['state'] for row in db.rows(select(RagWork.work_id,RagWork.state).where(RagWork.work_id.in_(baselines)))} if baselines else {}
    out=[]
    for row in rows:
        peer=row['comparison'] or {}
        if not peer.get('work_id'):continue
        mine=(row['state'] or {}).get('configs') or {}
        theirs=(states.get(peer['work_id']) or {}).get('configs')
        # 비교 전 작업과 단계 설정이 달라진 단계만 (비교 전 작업이 없으면 알 수 없음)
        changed=[stage for stage in mine if theirs is not None and mine.get(stage)!=theirs.get(stage)] if theirs is not None else None
        out.append({'work_id':row['work_id'],'name':row['name'],'created_by':row['owner'],'updated_at':row['updated_at'],
                    'baseline_id':peer['work_id'],'baseline_name':peer.get('name') or '비교 전 작업','changed_stages':changed})
    return out


def reuse(work_id: str, owner: str, req: ComparisonRequest) -> dict:
    work=get_record(work_id,owner,shared=True)
    check_revision(work,req.revision)
    state={**work['state'],'reused_from':work_id}
    return _insert(owner,req.name or f"{work['name'][:100]} · 내 작업",work['source_file'],work['source_version'],work['question'],state)
