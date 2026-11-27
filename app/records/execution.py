"""Server computation returns records to the requesting agent; git sync publishes them on the site."""
from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.config import PipelineConfig
from app.errors import Conflict
from app.records import store
from app.records.files import load_manifest
from app.workers import queue


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_yaml: str = Field(min_length=1, max_length=2_000_000)
    dataset: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    dataset_jsonl: str | None = Field(default=None, max_length=32_000_000)
    title: str = Field(min_length=1, max_length=200)
    hypothesis: str = Field(default="", max_length=20000)
    parent: str | None = Field(default=None, pattern=r"^(rec_[0-9]{8}T[0-9]{6}_[0-9a-f]{8}|[0-9a-f]{64})$")
    generate: bool = True
    repeats: int = Field(default=1, ge=1, le=20)
    notes: str | None = Field(default=None, max_length=1_000_000)
    replay: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    require_clean: bool = False
    input_blobs: dict[str, str] = Field(default_factory=dict, max_length=100)


def directory(job_id: str) -> Path:
    if not re.fullmatch(r"job_[A-Za-z0-9_]+", job_id):
        raise ValueError("작업 ID 형식이 잘못되었습니다.")
    return store.store_dir() / "staging" / "runs" / job_id


def request(body: RunRequest, owner: str, key: str | None = None) -> dict:
    from app.evaluation.dataset import eval_dir, load_dataset_path
    from app.evaluation.annotations import AnnotatedEvaluationCase
    from app.records.export import code_state
    from app.storage import input_blobs
    import hashlib
    for digest, content in body.input_blobs.items():
        if hashlib.sha256(content.encode()).hexdigest() != digest:
            raise ValueError("직접 입력 원문의 SHA-256 이 맞지 않습니다.")
        input_blobs.put(content)
    cfg = PipelineConfig.from_yaml_str(body.config_yaml)
    from app.records.execution_keys import require_personal_key
    require_personal_key(cfg, body.generate, key, prebuilt=bool(body.replay))
    if body.replay:
        source = store.get_record(body.replay)
        original_cfg = PipelineConfig.from_yaml_str(store.config_text(body.replay))
        if cfg.index_part() != original_cfg.index_part():
            raise ValueError('공유 벡터의 파싱·청킹·임베딩 설정과 다릅니다.')
    if body.parent:
        store.get_record(body.parent)
    if body.require_clean and code_state()[0]["dirty"]:
        raise Conflict("서버에 커밋하지 않은 코드 변경이 있습니다 (--require-clean).")
    if body.dataset_jsonl is None:
        path = eval_dir() / f"{body.dataset}.jsonl"
        if not path.is_file():
            raise ValueError(f"데이터셋을 찾을 수 없습니다: {body.dataset}")
        cases, _ = load_dataset_path(path)
        body = body.model_copy(update={"dataset_jsonl": path.read_text(encoding="utf-8")})
    else:
        cases = [AnnotatedEvaluationCase.model_validate_json(line) for line in body.dataset_jsonl.splitlines()
                 if line.strip() and not line.lstrip().startswith("//")]
    if not cases or len({case.question_id for case in cases}) != len(cases):
        raise ValueError("데이터셋에는 중복되지 않는 question_id 를 가진 문항이 필요합니다.")
    return queue.enqueue(queue.RUN_RECORD,
        {**body.model_dump(exclude={"input_blobs"}), "config_yaml": cfg.to_yaml()}, owner, key=key)


def execute(job: dict, key: str | None, progress) -> dict:
    from app.experiments.runner import create_experiment, run_experiment
    from app.records.export import code_state, export_experiment
    body = RunRequest.model_validate(job["payload"])
    code = code_state()
    if body.require_clean and code[0]["dirty"]:
        raise Conflict("서버 코드가 요청 이후 변경되었습니다 (--require-clean).")
    work = directory(job["job_id"])
    work.mkdir(parents=True, exist_ok=True)
    dataset = work / "dataset.jsonl"
    dataset.write_text(body.dataset_jsonl, encoding="utf-8")
    cfg = PipelineConfig.from_yaml_str(body.config_yaml)
    from app.records.execution_keys import require_personal_key
    require_personal_key(cfg, body.generate, key, prebuilt=bool(body.replay))
    progress("서버에서 문서 처리·임베딩·검색·리랭킹 실행")
    exp_id = create_experiment(body.title, job["owner"], cfg, body.dataset, hypothesis=body.hypothesis,
        repeats=body.repeats, generate=body.generate, dataset_path=dataset,
        extra_notes={"prebuilt_replay": body.replay} if body.replay else None)
    run_experiment(exp_id, progress=progress, openai_api_key=key)
    progress("문서 처리·문항 결과·단계 Trace를 기록으로 내보내는 중")
    manifest = export_experiment(exp_id, work / "out",
        author=job["owner"], parent=body.parent, code=code, notes_md=body.notes, dataset_file=dataset,
        source={"kind": "server_experiment", "job_id": job["job_id"]})
    from app.replays.export import from_record, references
    result = from_record(work / 'out' / manifest.record_id, work / 'assets', parent=body.parent)
    return {"replay_id": result['id'], "metrics": manifest.metrics,
            "files": len(references(result['manifest'])), "published": False}


def result_file(job_id: str, owner: str, path: str) -> Path:
    from sqlalchemy.exc import NoResultFound
    job = queue.get(job_id, kinds=(queue.RUN_RECORD,), owner=owner)
    if job["status"] != "done":
        raise Conflict("실험이 완료된 뒤 결과를 받을 수 있습니다.")
    if job['result'].get('replay_id'):
        import json
        from app.replays.export import references
        from app.replays.assets import Ref
        root = directory(job_id) / 'assets'
        replay_path = 'experiment-data/replay/' + job['result']['replay_id'] + '.replay.json'
        replay = json.loads((root / replay_path).read_text())
        allowed = {Ref.model_validate(ref).path for ref in references(replay)} | {replay_path}
        # Older clients may still download the private compatibility export.
        if not path.startswith('experiment-data/'):
            from app.records.files import load_manifest
            old = next((directory(job_id) / 'out').glob('*/record.json'), None)
            if old:
                m = load_manifest(old.parent)
                if path == 'record.json' or path in m.files:
                    return old.parent / path
        if path not in allowed:
            raise NoResultFound('replay에 그 자산이 없습니다.')
        return root / path
    root = directory(job_id) / "out" / job["result"]["record_id"]
    manifest = load_manifest(root)
    if path != "record.json" and path not in manifest.files:
        raise NoResultFound("기록에 그 파일이 없습니다.")
    return root / path
