"""실험 화면의 '새 실험': 평가셋 → 기준 A → (선택) 한 단계만 바꾼 B → 실행 전 기록.

기준 A 는 팀 기본 설정이나 기존 실험에서 시작한다. A 의 데이터(파싱·청킹·임베딩 결과)는 설정대로 만들거나,
이미 있는 데이터(준비된 공유 인덱스, 데이터 탭에 저장한 임베딩 결과)를 그대로 쓴다. 기존 데이터를 고르면
실행할 때 파싱·청킹·임베딩을 다시 하지 않는다.
B 는 A 에서 단계 하나(또는 데이터 하나)만 바꾼다 — 한 번에 한 변수만 비교한다 (PRD FR-03).
기존 실험이 같은 평가셋으로 이미 끝났으면 그 결과를 A 로 그대로 쓰고 B 만 실행한다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import update
from sqlalchemy.exc import NoResultFound

from app.config import PipelineConfig, baseline_config, get_settings
from app.evaluation.dataset import load_dataset
from app.experiments import notes, runner, setup, shared_indexes
from app.experiments.data_versions import VersionRef
from app.pipeline import stages
from app.pipeline.index_store import ensure_vector_index
from app.pipeline.offline import dataset_version, list_pdfs, require_pdf
from app.pipeline.presets import apply_quick, bind_to_index, default_online
from app.pipeline.resolve import shared_index_pipeline
from app.storage import db
from app.storage.artifacts import read_json
from app.storage.index_records import get_index_row
from app.storage.models import Experiment
from app.storage.status import ExperimentStatus

DIRECT = "직접 입력"  # 평가셋 대신 질문을 직접 입력한 실험의 데이터셋 이름
DATA_STAGES = ("parse", "chunking", "embed")
STAGE_LABELS = {"parse": "파싱", "chunking": "청킹", "embed": "임베딩", "retrieval": "검색", "answer": "답변",
                "data": "데이터", **{stage.key: stage.label for stage in stages.WORKFLOW if stage.key not in DATA_STAGES}}
# 파이프라인 설정의 최상위 항목 → 단계 (A·B 의 차이를 단계로 묶어 보여 줄 때)
FIELD_STAGE = {"parse": "parse", "chunking": "chunking", "indexes": "embed", "query": "query",
               "query_embedding": "query_embedding", "retrieval": "retrieval", "post": "rerank", "context": "context",
               "prompt": "prompt", "generation": "generation", "validation": "validation"}
# 팀 기본 설정에서 그대로 꺼낼 수 있는 단계 (나머지는 저장한 설정을 골라야 한다)
BASELINE_STAGES = ("parse", "chunking", "embed", "answer", "query", "context", "prompt", "generation", "validation")


class DataChoice(BaseModel):
    """이미 있는 데이터: 준비된 공유 인덱스 하나, 또는 데이터 탭에 저장한 임베딩 결과(문서마다 하나)."""
    model_config = ConfigDict(extra="forbid")
    index_version: str | None = None
    sources: list[VersionRef] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.index_version) == bool(self.sources):
            raise ValueError("기존 인덱스 하나 또는 저장한 임베딩 결과를 고르세요.")
        if any(ref.kind not in {"version", "work"} for ref in self.sources):
            raise ValueError("저장한 임베딩 결과를 고르세요. 공유 인덱스는 인덱스로 고르세요.")
        return self


class Change(BaseModel):
    """B 에서 바꿀 한 가지. stage='data' 면 data 를, 아니면 value(저장한 설정 ID·데이터 버전, 없으면 팀 기본)를 쓴다."""
    model_config = ConfigDict(extra="forbid")
    stage: setup.Stage | Literal["data"]
    value: setup.Selection | None = None
    data: DataChoice | None = None
    patch: dict[str, int | float] | None = Field(default=None,min_length=1,max_length=1)
    config: dict[str, Any] | None = None

    @model_validator(mode="after")
    def matches_stage(self):
        if self.config is not None and (self.value is not None or self.patch is not None or self.data is not None):
            raise ValueError('변경할 설정은 한 가지 방식으로 입력하세요.')
        if self.patch and (self.value is not None or self.data is not None):raise ValueError('추천 옵션은 한 값만 바꿀 수 있어요.')
        if (self.stage == "data") != (self.data is not None):
            raise ValueError("데이터를 바꿀 때만 데이터를 고르세요.")
        return self


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("", max_length=200)
    owner: str = Field("", max_length=120)
    dataset: str | None = None
    questions: list[setup.Nonempty] = Field(default_factory=list, max_length=200)
    base_experiment: str | None = None
    base_work: str | None = None
    base_config_hash: str | None = Field(None, max_length=120)
    data: DataChoice | None = None
    a: dict[setup.Stage, setup.Selection] = Field(default_factory=dict)
    change: Change | None = None
    purpose: str = Field("", max_length=2000)
    hypothesis: str = Field("", max_length=2000)
    expected_result: notes.LongText = ""
    falsification_criteria: notes.LongText = ""
    repeats: int = Field(1, ge=1, le=20)
    generate: bool = False

    @model_validator(mode="after")
    def consistent(self):
        if bool(self.dataset) == bool(self.questions):
            raise ValueError("평가셋을 고르거나 질문을 직접 입력하세요.")
        if self.base_work and (self.base_experiment or self.data or self.a):
            raise ValueError("작업을 A로 쓰면 그 작업의 설정과 문서를 그대로 써요.")
        if self.base_experiment and (self.data or self.a):
            raise ValueError("기존 실험에서 시작하면 설정과 데이터는 그 실험의 것을 씁니다.")
        if self.data and any(stage in DATA_STAGES for stage in self.a):
            raise ValueError("기존 데이터를 쓰면 파싱·청킹·임베딩은 그 데이터의 설정을 따릅니다.")
        return self


class BaseChoice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    base_experiment: str | None = None
    base_work: str | None = None
    data: DataChoice | None = None


def describe_base(choice: BaseChoice, owner: str) -> dict:
    """Read the actual baseline before choosing questions; never run or modify it."""
    from app.learning.traces import snapshot_configs
    request = Plan(dataset='__baseline__', **choice.model_dump(exclude_none=True))
    arm, _ = _base(request, owner, '')
    config = arm.cfg.model_dump()
    values = snapshot_configs(config)
    workflow = [{**item, 'config': values[item['key']]} for item in stages.templates(arm.cfg)]
    source = runner.get_experiment(choice.base_experiment) if choice.base_experiment else None
    return {'config': config, 'workflow': workflow, 'config_hash': arm.cfg.config_hash(),
            'label': arm.labels.get('base', '팀 기본 설정'), 'data': _describe_data(arm.data, owner),
            'questions': (source or {}).get('notes', {}).get('questions', []),
            'dataset': (source or {}).get('dataset_name'),
            'generate': (source or {}).get('notes', {}).get('generate', False),
            'repeats': (source or {}).get('notes', {}).get('repeats', 1)}


@dataclass
class Arm:
    cfg: PipelineConfig
    data: dict | None = None                 # 실험 notes["data"] (없으면 설정대로 인덱스를 만든다)
    labels: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 기존 데이터
# ---------------------------------------------------------------------------
def _choice(data: dict | DataChoice) -> DataChoice:
    return data if isinstance(data, DataChoice) else DataChoice.model_validate(data)


def data_pipeline(data: dict | DataChoice, owner: str) -> dict:
    """기존 데이터의 인덱스 설정 {parse, chunking, indexes} (실험 설정의 인덱스 부분이 이것과 같아야 한다)."""
    choice = _choice(data)
    if choice.index_version:
        pipeline = shared_index_pipeline(choice.index_version)
    else:
        snapshot, _ = shared_indexes.saved_sources(choice.sources, owner)
        pipeline = shared_indexes.source_pipeline(snapshot)
    # 실험 설정(cfg.index_part())과 같은 형태로 정규화한다. 직접 입력 원문이 그대로 남은 예전 행도 참조로 바뀐다.
    return _index_part(pipeline)


def _index_part(pipeline: dict) -> dict:
    # 검색 단계는 인덱스 구조에 맞는 기본값으로 채워 검증한다 (index_part 에는 들어가지 않는다).
    data = {key: pipeline[key] for key in ("parse", "chunking", "indexes")}
    return PipelineConfig.model_validate({**data, **default_online(data)}).index_part()


def data_documents(data: dict | DataChoice, owner: str) -> list[str]:
    choice = _choice(data)
    if choice.index_version:
        manifest = read_json(f"indexes/{choice.index_version}/manifest.json") or {}
        return manifest.get("documents") or [path.name for path in list_pdfs()]
    snapshot, _ = shared_indexes.saved_sources(choice.sources, owner)
    return [document["source_file"] for document in snapshot.payloads["parse"]["documents"]]


def prepare_data(data: dict | DataChoice, owner: str, progress: Callable[[str], None]) -> str:
    """실행 직전: 기존 데이터로 검색할 인덱스를 준비하고 그 버전을 돌려준다. 다시 파싱·임베딩하지 않는다."""
    choice = _choice(data)
    if choice.sources:
        request = shared_indexes.SharedIndexRequest(sources=choice.sources)
        return shared_indexes.build(request, owner, progress)["index_version"]
    iv = choice.index_version
    row = get_index_row(iv)
    if row is None or row["work_id"] is not None or row["status"] != "ready":
        raise NoResultFound(f"인덱스 {iv} 를 찾을 수 없습니다.")
    paths = [require_pdf(name) for name in data_documents(choice, owner)]
    if dataset_version(paths) != row["dataset_version"]:
        raise RuntimeError(f"인덱스 {iv} 를 만든 뒤 원본 PDF가 바뀌었습니다. 새 데이터를 고르세요.")
    if row["embedding_dim"] and ensure_vector_index(iv):
        progress(f"인덱스 {iv} 의 저장된 벡터를 현재 Qdrant 에 복원했습니다")
    progress(f"기존 데이터 {iv} 를 사용합니다 (파싱·청킹·임베딩 생략)")
    return iv


def _experiment_data(exp: dict, cfg: PipelineConfig) -> dict | None:
    """기존 실험이 실제로 검색한 데이터. 그 실험의 인덱스가 남아 있으면 그 인덱스를 그대로 다시 쓰고,
    아직 실행 전이면 그 실험이 고른 기존 데이터를 쓴다."""
    iv = exp.get("index_version")
    row = get_index_row(iv) if iv else None
    if row and row["work_id"] is None and row["status"] == "ready" and _index_part(row["pipeline"]) == cfg.index_part():
        return {"index_version": iv}
    return (exp.get("notes") or {}).get("data")


# ---------------------------------------------------------------------------
# 단계 하나 바꾸기
# ---------------------------------------------------------------------------
def _baseline_stage(stage: str) -> dict:
    if stage not in BASELINE_STAGES:
        raise ValueError(f"{STAGE_LABELS.get(stage, stage)}은(는) 팀 기본값을 고를 수 없습니다. 저장한 설정을 고르세요.")
    base = baseline_config().model_dump()
    if stage == "embed":
        return base["indexes"][-1]["embedder"]
    if stage == "answer":
        return {key: base[key] for key in setup.ANSWER_FIELDS}
    if stage in ("query", "validation"):
        return {"steps": base[stage]}
    return base[stage]


def _with_offline(cfg: PipelineConfig, stage: str, config: dict) -> tuple[PipelineConfig, list[str]]:
    """인덱스 부분의 한 단계만 바꾼다. 검색 이후 설정은 그대로 두고, 인덱스 구조가 달라져 검색 단계가
    맞지 않을 때만 기본 검색 단계로 바꾼다 (그때는 notes 로 알린다)."""
    pipeline = cfg.index_part()
    if stage == "parse":
        pipeline["parse"] = config
    elif stage == "chunking":
        pipeline["chunking"] = config
        levels = [level["name"] for level in config["levels"]]
        for index in pipeline["indexes"]:
            if index["level"] not in levels:
                index["level"] = levels[-1]
    else:
        targets = [index for index in pipeline["indexes"] if index.get("embedder")] or pipeline["indexes"][-1:]
        for index in targets:
            index["embedder"] = config
    return bind_to_index(cfg, pipeline)


def apply_stage(cfg: PipelineConfig, stage: str, config: dict) -> tuple[PipelineConfig, list[str]]:
    if stage in DATA_STAGES:
        return _with_offline(cfg, stage, config)
    if stage == "retrieval":
        return apply_quick(cfg, **config), []
    data = cfg.model_dump()
    if stage == "answer":
        data.update(config)
        return PipelineConfig.model_validate(data), []
    return PipelineConfig.model_validate(stages.apply(data, {stage: config})), []


def _stage_value(stage: str, value: setup.Selection | None, owner: str) -> tuple[dict, str]:
    if value is None:
        return _baseline_stage(stage), "팀 기본 설정"
    return setup.selection_config(stage, value, owner)


def _data_stages(left: dict, right: dict) -> list[str]:
    """두 인덱스 설정에서 다른 단계 (임베딩은 표현·임베딩 모델만 비교한다. 인덱스 이름은 상관없다)."""
    def embedding(pipeline: dict) -> list:
        return [(index.get("represent"), index.get("embedder")) for index in pipeline["indexes"]]
    out = [stage for stage in ("parse", "chunking") if left[stage] != right[stage]]
    return out + (["embed"] if embedding(left) != embedding(right) else [])


def _describe_data(data: dict | None, owner: str) -> dict:
    if not data:
        return {"kind": "build"}
    choice = _choice(data)
    described = {"kind": "index" if choice.index_version else "sources", "documents": data_documents(choice, owner)}
    if choice.index_version:
        described["index_version"] = choice.index_version
    else:
        described["sources"] = [ref.model_dump(mode="json") for ref in choice.sources]
    return described


# ---------------------------------------------------------------------------
# A·B 만들기
# ---------------------------------------------------------------------------
def _cases(plan: Plan) -> tuple[list, str]:
    if plan.questions:
        return runner._load_questions(DIRECT, plan.questions)
    try:
        return load_dataset(plan.dataset)
    except FileNotFoundError as exc:
        raise NoResultFound(f"평가셋 {plan.dataset} 을 찾을 수 없습니다.") from exc


def _base(plan: Plan, owner: str, dv: str) -> tuple[Arm, str | None]:
    """기준 A 와, 그대로 다시 쓸 수 있는 기존 실험 ID (없으면 None)."""
    if plan.base_work:
        from app.experiments.workbench.records import experiment_config, get_record
        work = get_record(plan.base_work, owner, shared=True)
        cfg = PipelineConfig.model_validate(experiment_config(plan.base_work, owner))
        attempt = work["state"]["outputs"].get("embed")
        if attempt:
            data = {"sources": [{"kind": "work", "record_id": attempt}]}
            # 저장된 결과의 실제 인덱스 설정을 사용하고 원본 PDF도 확인한다.
            cfg, extra = bind_to_index(cfg, data_pipeline(data, owner))
            return Arm(cfg, data, {"base": work["name"]}, extra), None
        return Arm(cfg, labels={"base": work["name"]}, notes=[
            "기준 작업의 색인이 아직 완료되지 않아 설정과 문서를 가져와 파싱·청킹·임베딩을 준비합니다."
        ]), None
    if plan.base_experiment:
        exp = runner.get_experiment(plan.base_experiment)
        cfg = PipelineConfig.from_yaml_str(exp["config_yaml"])
        options = exp.get("notes") or {}
        same_cases = (exp["dataset_name"] == (plan.dataset or DIRECT) and exp["dataset_version"] == dv
                      and (options.get("questions") or []) == plan.questions)
        same_run = int(options.get("repeats", 1)) == plan.repeats and bool(options.get("generate", True)) == plan.generate
        # A/B 비교일 때만 끝난 결과를 다시 쓴다. B 없이 고르면 같은 설정·데이터로 다시 실행한다 (재현 실행).
        done = exp["status"] == ExperimentStatus.DONE and same_cases and same_run
        reuse = exp["experiment_id"] if plan.change and done else None
        return Arm(cfg, _experiment_data(exp, cfg), {"base": exp["name"]}), reuse
    arm = Arm(baseline_config(), labels={"base": "팀 기본 설정"})
    if plan.data:
        arm.cfg, arm.notes = bind_to_index(arm.cfg, data_pipeline(plan.data, owner))
        arm.data = plan.data.model_dump(mode="json", exclude_defaults=True)
    for stage, value in plan.a.items():
        config, arm.labels[stage] = _stage_value(stage, value, owner)
        arm.cfg, extra = apply_stage(arm.cfg, stage, config)
        arm.notes += extra
    return arm, None


def _variant(a: Arm, change: Change, owner: str) -> Arm:
    if change.stage == "data":
        pipeline = data_pipeline(change.data, owner)
        differs = _data_stages(a.cfg.index_part(), pipeline)
        if len(differs) > 1:
            names = "·".join(STAGE_LABELS[stage] for stage in differs)
            raise ValueError(f"A와 고른 데이터는 {names} 단계가 다릅니다. 한 단계만 다른 데이터를 고르세요.")
        cfg, extra = bind_to_index(a.cfg, pipeline)
        data = change.data.model_dump(mode="json", exclude_defaults=True)
        if data == a.data:
            raise ValueError("B에서 A와 다른 데이터를 고르세요.")
        return Arm(cfg, data, {"data": change.data.index_version or "저장한 임베딩 결과"}, extra)
    if change.config is not None:
        if change.stage not in stages.BY_KEY:
            raise ValueError('직접 수정할 단계를 선택하세요.')
        config = stages.normalize(change.stage, change.config)
        label = STAGE_LABELS[change.stage]
    elif change.patch:
        from copy import deepcopy
        from app.learning.traces import snapshot_configs
        allowed={'dense':{'top_k'},'bm25':{'top_k'},'context':{'max_tokens'},'generation':{'temperature','max_output_tokens'},'rerank':{'top_k'}}
        if change.stage not in allowed or not set(change.patch)<=allowed[change.stage]:raise ValueError('이 단계에서 바꿀 수 없는 추천 옵션이에요.')
        config=deepcopy(snapshot_configs(a.cfg.model_dump())[change.stage])
        target=config.get('step',config)
        if not target:raise ValueError('사용 중인 단계의 옵션을 골라 주세요.')
        key,value=next(iter(change.patch.items()))
        maximum={'top_k':500,'max_tokens':100000,'max_output_tokens':100000,'temperature':2}[key]
        if not (0 if key=='temperature' else 1)<=value<=maximum:raise ValueError('추천 옵션 값이 범위를 벗어났어요.')
        if key!='temperature' and int(value)!=value:raise ValueError('개수와 길이는 정수로 적어 주세요.')
        target.setdefault('params',{})[key]=value if key=='temperature' else int(value)
        label='한 옵션만 바꾸기'
    else:
        config, label = _stage_value(change.stage, change.value, owner)
    cfg, extra = apply_stage(a.cfg, change.stage, config)
    if cfg.config_hash() == a.cfg.config_hash():
        raise ValueError(f"B의 {STAGE_LABELS.get(change.stage, change.stage)} 설정이 A와 같습니다. 다른 값을 고르세요.")
    # 인덱스 부분을 바꾸면 B 의 데이터는 바뀐 설정대로 새로 만든다. 검색 이후만 바꾸면 A 와 같은 데이터를 쓴다.
    data = None if change.stage in DATA_STAGES else a.data
    if change.stage in DATA_STAGES and a.data:
        extra = [*extra, "B는 바꾼 설정으로 파싱·청킹·임베딩을 새로 합니다 (A는 고른 기존 데이터를 그대로 씁니다)."]
    return Arm(cfg, data, {change.stage: label}, extra)


def _short(value: Any, limit: int = 160) -> Any:
    """화면에 보여 줄 설정 값 (긴 값은 줄인다. 직접 입력 원문은 설정에 참조로만 있다)."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "…"


def _resolve(plan: Plan, owner: str) -> tuple[list, str, Arm, str | None, Arm | None]:
    cases, dv = _cases(plan)
    a, reuse = _base(plan, owner, dv)
    if plan.base_config_hash and plan.base_config_hash != a.cfg.config_hash():
        from app.errors import Conflict
        raise Conflict('기준 설정이 변경되었습니다. 기준을 다시 선택하고 변경값을 확인하세요.')
    b = _variant(a, plan.change, owner) if plan.change else None
    gold = {case.gold_source_file for case in cases if getattr(case, "gold_source_file", None)}
    for arm in filter(None, (a, b)):
        if arm.data:
            missing = sorted(gold - set(data_documents(arm.data, owner)))
            if missing:
                raise ValueError(f"고른 데이터에 평가셋 문서가 없습니다: {', '.join(missing)}. 그 문서의 결과도 함께 고르세요.")
    return cases, dv, a, reuse, b


def preview(plan: Plan, owner: str) -> dict:
    """만들기 전에 화면에 보여 줄 A·B 요약: A 를 다시 쓰는지, 각자 쓸 데이터, B 에서 바뀌는 항목."""
    cases, _, a, reuse, b = _resolve(plan, owner)
    out = {"questions": len(cases), "notes": a.notes + (b.notes if b else []),
           "a": {"reuse": reuse, "data": _describe_data(a.data, owner), "config_hash": a.cfg.config_hash()}, "b": None}
    if b:
        diff = runner.diff_config(a.cfg.model_dump(), b.cfg.model_dump())
        out["b"] = {"data": _describe_data(b.data, owner), "config_hash": b.cfg.config_hash(),
                    "stages": sorted({FIELD_STAGE.get(path.split(".")[0].split("[")[0], path.split(".")[0])
                                      for path in diff}),
                    "changes": [{"path": path, "a": _short(left), "b": _short(right)}
                                for path, (left, right) in list(diff.items())[:40]]}
    if b and plan.change.patch:
        from app.learning.traces import snapshot_configs
        out['b']['stage_config']=snapshot_configs(b.cfg.model_dump())[plan.change.stage]
    out['requires_openai'] = any(_needs_openai(arm, plan.generate)
                                 for arm, new in ((a, reuse is None), (b, b is not None)) if new)
    return out


def _needs_openai(arm: Arm, generate: bool) -> bool:
    embeds = any(index.embedder and index.embedder.op == "openai" for index in arm.cfg.indexes)
    summaries = not arm.data and any(index.represent.op == 'llm_summary' for index in arm.cfg.indexes)
    return embeds or summaries or (generate and arm.cfg.generation.op == "openai")


def create(plan: Plan, owner: str, key: str | None, author: str | None = None) -> dict:
    """owner: 저장 결과를 읽을 계정 (로그인 계정). author: 실험 담당자로 남길 이름 (로그인을 끄면 입력한 이름)."""
    author = author or owner
    _, _, a, reuse, b = _resolve(plan, owner)
    runs = [arm for arm, new in ((a, reuse is None), (b, b is not None)) if new]
    requires_openai = any(_needs_openai(arm, plan.generate) for arm in runs)
    if requires_openai and not (key or get_settings().openai_api_key):
        raise ValueError("접속 설정에 OpenAI API 키를 입력하세요.")
    browser_key = False  # Personal credentials are encrypted in the same durable queue as team runs.
    dataset = plan.dataset or DIRECT
    questions = plan.questions or None
    subject = plan.dataset or plan.questions[0][:60]
    title = plan.name.strip() or (f"{subject} / {STAGE_LABELS.get(plan.change.stage, plan.change.stage)} 비교"
                                  if plan.change else subject)

    inherited_documents=[]
    if plan.base_experiment:
        parent_exp=runner.get_experiment(plan.base_experiment)
        inherited_documents=(parent_exp.get('notes') or {}).get('documents') or []
        if not inherited_documents and (parent_exp.get('notes') or {}).get('data'):
            inherited_documents=data_documents(parent_exp['notes']['data'],owner)
        if not inherited_documents and parent_exp.get('index_version'):
            inherited_documents=(read_json(f"indexes/{parent_exp['index_version']}/manifest.json") or {}).get('documents') or []

    elif plan.base_work:
        from app.experiments.workbench.records import get_record
        inherited_documents=get_record(plan.base_work,owner,shared=True)['state']['source_files']

    elif plan.data:
        inherited_documents=data_documents(plan.data,owner)

    def new(arm: Arm, name: str, parent: str | None, extra: dict) -> str:
        sources = {stage: value.model_dump(mode="json") if isinstance(value, BaseModel) else value
                   for stage, value in plan.a.items()}
        if b and (extra.get("comparison") or {}).get("position") == 1 and plan.change.value is not None:
            value = plan.change.value
            sources[plan.change.stage] = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
        if sources:
            extra = {"stage_sources": sources, **extra}
        if inherited_documents:extra={'documents':inherited_documents,**extra}
        if plan.base_work:extra={'base_work':plan.base_work,**extra}
        if arm.data:  # 실행할 때도 이 계정으로 저장 결과를 읽는다
            extra = {"data": arm.data, "data_owner": owner, **extra}
        return runner.create_experiment(name, author, arm.cfg, dataset, plan.purpose, plan.hypothesis, parent,
                                        plan.repeats, plan.generate, questions=questions, extra_notes=extra)

    with db.transaction() as session:
        a_id = reuse or new(a, f"{title} / A" if b else title, plan.base_experiment, {})
        ids = [a_id]
        if b:
            pair = {"browser_key": browser_key, "provider": b.cfg.generation.op}
            b_id = new(b, f"{title} / B", a_id, {"comparison": {"peer": a_id, "position": 1, "settings": b.labels, **pair}})
            ids.append(b_id)
            if not reuse:
                exp = runner.get_experiment(a_id)
                comparison = {"peer": b_id, "position": 0, "settings": a.labels, **pair}
                db.execute(update(Experiment).where(Experiment.experiment_id == a_id)
                           .values(notes={**exp["notes"], "comparison": comparison}))
        notes.record_before_run(session, ids[-1], author, expected_result=plan.expected_result,
                                falsification_criteria=plan.falsification_criteria)
        created = ids[1:] if reuse else ids
        jobs = [runner.queue_experiment(exp_id, author, key=key) if requires_openai and key
                else runner.queue_experiment(exp_id, author) for exp_id in created]
    return {"experiments": ids, "created": created, "reused": reuse, "job_ids": jobs, "browser_key": browser_key}
