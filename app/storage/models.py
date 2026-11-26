"""영속 모델. 테이블·JSON 열·제약·인덱스의 단일 정의 (SQLAlchemy 2 ORM)."""
from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, CheckConstraint, Float, Index, Integer, LargeBinary, Text, UniqueConstraint, literal, or_
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.storage.status import ACTIVE, ExperimentStatus, IndexStatus, JobStatus, RunStatus


class Base(DeclarativeBase):
    pass


class TeamMember(Base):
    """PR #14(팀 공용 실험 이력)와 같은 테이블. 본인이 정한 표시 이름만 저장한다."""
    __tablename__ = "team_members"
    account: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class VersionAlias(Base):
    __tablename__ = "version_aliases"
    owner: Mapped[str] = mapped_column(Text, primary_key=True)
    stage: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    record_id: Mapped[str] = mapped_column(Text, primary_key=True)
    document: Mapped[str] = mapped_column(Text, primary_key=True)
    alias: Mapped[str] = mapped_column(Text)


class IndexVersionRecord(Base):
    __tablename__ = "index_versions"

    index_version: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_version: Mapped[str] = mapped_column(Text, nullable=False)
    pipeline: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    chunk_count: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0, server_default='0')
    embedding_dim: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0, server_default='0')
    status: Mapped[str] = mapped_column(Text, nullable=False)
    trace_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    git_commit_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    work_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class IndexBuildHead(Base):
    __tablename__ = "index_build_heads"

    build_key: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    index_version: Mapped[str] = mapped_column(Text, nullable=False)


class RunnerAuth(Base):
    __tablename__ = "submission_runner_auth"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
    token_digest: Mapped[str | None] = mapped_column(Text, nullable=True)
    issued_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class PersonalOpenAIKey(Base):
    __tablename__ = "personal_openai_keys"

    subject: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    credential: Mapped[str] = mapped_column(Text, nullable=False)


class AgentSubmission(Base):
    __tablename__ = "agent_submissions"

    submission_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    work_id: Mapped[str] = mapped_column(Text, nullable=False)
    work_name: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    index_version: Mapped[str] = mapped_column(Text, nullable=False)
    commit_sha: Mapped[str] = mapped_column(Text, nullable=False)
    config_hash: Mapped[str] = mapped_column(Text, nullable=False)
    config: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    activated_at: Mapped[str] = mapped_column(Text, nullable=False)
    activated_by: Mapped[str] = mapped_column(Text, nullable=False)
    finished_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_by: Mapped[str | None] = mapped_column(Text, nullable=True)


class Experiment(Base):
    __tablename__ = "experiments"

    experiment_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    hypothesis: Mapped[str | None] = mapped_column(Text, nullable=True)
    parent_experiment_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_fields: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    config_yaml: Mapped[str] = mapped_column(Text, nullable=False)
    pipeline_config_hash: Mapped[str] = mapped_column(Text, nullable=False)
    dataset_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    index_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    git_commit_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default='created', server_default='created')
    summary: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    adopted: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    active_attempt: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ExperimentNote(Base):
    __tablename__ = "experiment_notes"

    note_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    experiment_id: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by: Mapped[str] = mapped_column(Text, nullable=False)
    experiment_attempt: Mapped[str | None] = mapped_column(Text, nullable=True)
    pre_recorded_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    pre_recorded_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    verdict: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    last_request_id: Mapped[str | None] = mapped_column(Text, nullable=True)


class NoteRevision(Base):
    __tablename__ = "experiment_note_revisions"

    note_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
    saved_at: Mapped[str] = mapped_column(Text, nullable=False)
    saved_by: Mapped[str] = mapped_column(Text, nullable=False)
    experiment_attempt: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)


class StageSetting(Base):
    __tablename__ = "stage_settings"

    setting_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    config: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class RagWork(Base):
    __tablename__ = "rag_work"

    work_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    source_file: Mapped[str] = mapped_column(Text, nullable=False)
    source_version: Mapped[str] = mapped_column(Text, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default='0')
    state: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    comparison: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)


class WorkOutput(Base):
    __tablename__ = "rag_work_outputs"

    attempt_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    work_id: Mapped[str] = mapped_column(Text, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    config: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    summary: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    payload: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    inputs: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    started_at: Mapped[str] = mapped_column(Text, nullable=False)
    completed_at: Mapped[str] = mapped_column(Text, nullable=False)


class WorkTrace(Base):
    __tablename__ = "work_traces"

    trace_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    work_id: Mapped[str] = mapped_column(Text, nullable=False)


class McpSnapshot(Base):
    __tablename__ = "rag_mcp_snapshots"

    snapshot_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    work_id: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    side: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    source_file: Mapped[str] = mapped_column(Text, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    outputs: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)


class McpClient(Base):
    __tablename__ = "rag_mcp_clients"

    client_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    info: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)


class McpCredential(Base):
    __tablename__ = "rag_mcp_credentials"

    digest: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)


class ApiKey(Base):
    __tablename__ = "api_keys"

    owner: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    digest: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    hosted_domain: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    last_used_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    window_start: Mapped[str | None] = mapped_column(Text, nullable=True)
    window_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default='0')


class LabRun(Base):
    __tablename__ = "lab_runs"

    record_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    inputs: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)


class Job(Base):
    __tablename__ = "jobs"

    job_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    work_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    stage: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    credential: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    cancel_requested: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default='0')
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default='0')
    execution: Mapped[Any] = mapped_column(JSON, nullable=False, default=dict, server_default='{}')
    progress: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    result: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    invalidated: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class JobAcknowledgement(Base):
    __tablename__ = "job_acknowledgements"
    owner: Mapped[str] = mapped_column(Text, primary_key=True)
    job_id: Mapped[str] = mapped_column(Text, primary_key=True)
    acknowledged_at: Mapped[str] = mapped_column(Text, nullable=False)


class JobCheckpoint(Base):
    """Private in-progress results; published to WorkOutput only on successful completion."""
    __tablename__ = 'job_checkpoints'
    job_id: Mapped[str] = mapped_column(Text, primary_key=True)
    stage: Mapped[str] = mapped_column(Text, primary_key=True)
    output: Mapped[Any] = mapped_column(JSON, nullable=False)


class Run(Base):
    __tablename__ = "runs"

    run_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    experiment_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    experiment_attempt: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace_id: Mapped[str] = mapped_column(Text, nullable=False)
    question_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    question: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    pipeline_config_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    index_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    total_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    result_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class StageTrace(Base):
    __tablename__ = "stage_traces"

    stage_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    trace_id: Mapped[str] = mapped_column(Text, nullable=False)
    run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    parent_stage_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    stage_name: Mapped[str] = mapped_column(Text, nullable=False)
    stage_type: Mapped[str] = mapped_column(Text, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    input_reference: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    output_reference: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    config_snapshot: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    start_time: Mapped[str] = mapped_column(Text, nullable=False)
    end_time: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifacts: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    cache_hit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    cache_saved_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    cache_saved_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    depends_on: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=True)
    operator: Mapped[str | None] = mapped_column(Text, nullable=True)


class ModelCatalog(Base):
    __tablename__ = "openai_model_catalogs"

    cache_key: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    fetched_at: Mapped[float] = mapped_column(Float, nullable=False)
    models: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)


class CacheEntry(Base):
    __tablename__ = "cache_entries"

    stage: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    key: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    compute_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    last_hit_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default='0')


class EvalResult(Base):
    __tablename__ = "eval_results"

    run_id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    experiment_id: Mapped[str] = mapped_column(Text, nullable=False)
    question_id: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)


class Artifact(Base):
    __tablename__ = "artifacts"

    path: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str] = mapped_column(Text, nullable=False)
    byte_count: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    work_id: Mapped[str | None] = mapped_column(Text, nullable=True)


class InputBlob(Base):
    """연산자에 직접 넣은 큰 입력(manual 파서·청커의 JSON 원문). 내용의 SHA-256 으로 한 번만 저장하고
    설정에는 {sha256, chars} 참조만 남긴다 (설정이 작업·버전·인덱스·Trace 마다 복사되므로)."""
    __tablename__ = "input_blobs"

    sha256: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    chars: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class RemoteImport(Base):
    __tablename__ = "imports"
    import_id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    manifest: Mapped[Any] = mapped_column(JSON, nullable=False)
    job_id: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class ImportItem(Base):
    __tablename__ = "import_items"
    import_id: Mapped[str] = mapped_column(Text, primary_key=True)
    item_key: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    original_id: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    created: Mapped[int] = mapped_column(Integer, nullable=False)
    dependencies: Mapped[Any] = mapped_column(JSON, nullable=False)


class RemoteLab(Base):
    __tablename__ = "remote_labs"
    owner: Mapped[str] = mapped_column(Text, primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    device: Mapped[str] = mapped_column(Text, nullable=False)
    credential: Mapped[str] = mapped_column(Text, nullable=False)


class RemotePush(Base):
    __tablename__ = "remote_pushes"
    push_id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    manifest: Mapped[Any] = mapped_column(JSON, nullable=False)
    import_id: Mapped[str | None] = mapped_column(Text)
    job_id: Mapped[str | None] = mapped_column(Text)


def _check(model: type[Base], condition, name: str) -> None:
    model.__table__.append_constraint(CheckConstraint(condition, name=name))

for _model, _values in ((IndexVersionRecord, IndexStatus), (Experiment, ExperimentStatus),
                         (Job, JobStatus), (Run, RunStatus), (StageTrace, RunStatus)):
    _check(_model, _model.status.in_(tuple(_values)), f"ck_{_model.__tablename__}_status")

_check(RunnerAuth, RunnerAuth.id == 1, "ck_runner_singleton")
_check(RunnerAuth, RunnerAuth.token_digest.is_(None) == RunnerAuth.issued_at.is_(None), "ck_runner_token_time")
_check(McpCredential, McpCredential.kind.in_(("pending", "approval", "code", "access", "refresh")), "ck_mcp_kind")
_check(LabRun, LabRun.stage.in_(("pdf", "chunking", "embedding", "retrieval")), "ck_lab_stage")
_check(Job, or_(Job.credential.is_(None), Job.status.in_(ACTIVE)), "ck_job_credential")
_check(Job, (Job.kind == "work_step") == Job.work_id.is_not(None), "ck_job_work")
McpSnapshot.__table__.append_constraint(UniqueConstraint("work_id", "revision", "side", name="uq_mcp_revision"))
ExperimentNote.__table__.append_constraint(UniqueConstraint("experiment_id", name="uq_note_experiment"))
ApiKey.__table__.append_constraint(UniqueConstraint("digest", name="uq_api_digest"))

Index("ix_rag_work_owner_updated", RagWork.owner, RagWork.updated_at.desc())
Index("ix_rag_mcp_work", McpSnapshot.work_id, McpSnapshot.owner, McpSnapshot.created_at.desc())
Index("ix_rag_mcp_owner", McpSnapshot.owner, McpSnapshot.created_at.desc())
Index("ix_rag_mcp_credentials_expiry", McpCredential.expires_at)
Index("ix_lab_runs_history", LabRun.owner, LabRun.stage, LabRun.created_at.desc())
Index("ix_jobs_queue", Job.status, Job.kind, Job.created_at)
Index("ix_jobs_owner", Job.owner, Job.kind, Job.stage, Job.created_at.desc())
Index("ix_jobs_work", Job.work_id, Job.created_at.desc(), sqlite_where=Job.work_id.is_not(None))
Index("ix_jobs_work_active", Job.work_id, unique=True,
      sqlite_where=Job.work_id.is_not(None) & Job.status.in_(ACTIVE))
Index("ix_stage_trace", StageTrace.trace_id, StageTrace.seq)
Index("ix_eval_exp", EvalResult.experiment_id)
Index("ix_artifacts_category_updated", Artifact.category, Artifact.updated_at.desc(), Artifact.path)
Index("ix_work_outputs_history", WorkOutput.work_id, WorkOutput.stage)
Index("ix_runs_attempt", Run.experiment_id, Run.experiment_attempt)
Index("ix_agent_submissions_active", literal(1), unique=True,
      sqlite_where=AgentSubmission.finished_at.is_(None), _table=AgentSubmission.__table__)
