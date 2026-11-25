"""Saved stage settings and paired experiments with the same questions."""
from __future__ import annotations

from sqlalchemy import select, update
from app.storage.models import Experiment, StageSetting as StoredStageSetting

import logging
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.config import PipelineConfig, Step, baseline_config, get_settings
from sqlalchemy.exc import NoResultFound
from app.experiments import runner, data_versions, pdf_catalog, chunk_catalog, embedding_catalog, search_catalog
from app.observability.tracer import new_id
from app.pipeline import stages
from app.pipeline.presets import apply_quick
from app.schemas.models import utcnow
from app.storage import db
from app.storage.status import ExperimentStatus

logger = logging.getLogger(__name__)

Stage = Literal["parse", "chunking", "embed", "retrieval", "answer", stages.OnlineStage]
STAGES = ("parse", "chunking", "embed", "retrieval", "answer")
ANSWER_FIELDS = ("context", "prompt", "generation", "validation")
Nonempty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StageSetting(BaseModel):
    stage: Stage
    name: Nonempty
    config: dict[str, Any]


class SearchSetting(BaseModel):
    method: Literal["dense", "bm25", "hybrid"]
    top_k: int = Field(10, ge=1, le=500)
    model_filter: bool = True
    rerank: bool = False


class AnswerSetting(BaseModel):
    context: Step
    prompt: Step
    generation: Step
    validation: list[Step]


class Comparison(BaseModel):
    name: str = ""
    questions: list[Nonempty] = Field(min_length=1)
    a: dict[Stage, str | data_versions.VersionRef | None]
    b: dict[Stage, str | data_versions.VersionRef | None]
    provider: Literal["mock", "openai"] = "mock"
    model: str = ""


def _assemble(base: PipelineConfig, selections: dict[str, dict]) -> PipelineConfig:
    """저장된 단계 설정들(단계 → 설정)을 기준 설정에 적용한다."""
    data = stages.single_index_config(base, parse=selections.get("parse"), chunking=selections.get("chunking"),
                                      embedder=selections.get("embed"))
    data.update(selections.get("answer", {}))
    cfg = PipelineConfig.model_validate(data)
    if "retrieval" in selections:
        cfg = apply_quick(cfg, **selections["retrieval"])
    if any(stage in selections for stage in stages.ONLINE):
        cfg = PipelineConfig.model_validate(stages.apply(cfg.model_dump(), selections))
    return cfg


def _check_answer_model(cfg: PipelineConfig) -> None:
    if cfg.generation.op == "openai" and not cfg.generation.params.get("model"):
        raise ValueError("질의 실행에서 OpenAI 답변 모델 이름을 입력하세요.")


def settings() -> list[dict]:
    return db.rows(select(StoredStageSetting).order_by(StoredStageSetting.created_at.desc()))


def save_setting(req: StageSetting) -> dict:
    if req.stage == "retrieval":
        config = SearchSetting.model_validate(req.config).model_dump()
    elif req.stage == "answer":
        answer = AnswerSetting.model_validate(req.config)
        cfg = _assemble(baseline_config(), {"answer": answer.model_dump()})
        _check_answer_model(cfg)
        config = cfg.model_dump(include=set(ANSWER_FIELDS))
    else:
        config = stages.normalize(req.stage, req.config)
    setting = {"setting_id": new_id("setting"), "stage": req.stage, "name": req.name,
               "config": config, "created_at": utcnow().isoformat()}
    db.add(StoredStageSetting(**setting))
    return setting


Selection = str | data_versions.VersionRef


def selection_config(stage: str, choice: Selection, owner: str, by_id: dict[str, dict] | None = None) -> tuple[dict, str]:
    """실험 화면에서 고른 단계 값 → (그 단계 설정, 표시 이름).
    choice 는 저장한 단계 설정 ID 이거나, 데이터 탭에 저장한 버전(그 버전을 만든 설정을 가져온다)이다."""
    if isinstance(choice, str) and choice.startswith("builtin:"):
        if stage == "chunking" and choice in {"builtin:chunk400", "builtin:chunk900"}:
            size = 400 if choice.endswith("400") else 900
            config = baseline_config().chunking.model_dump()
            # Keep every other setting identical so this is a one-variable comparison.
            config["levels"][-1]["steps"] = [
                *[step for step in config["levels"][-1]["steps"] if step["op"] != "recursive"],
                {"op": "recursive", "params": {"size": size, "overlap": 80}},
            ]
            return stages.normalize(stage, config), f"조각 {size}자"
        if stage == "retrieval" and choice in {"builtin:dense", "builtin:hybrid"}:
            method = choice.split(":")[1]
            return SearchSetting(method=method).model_dump(), "뜻으로만 찾기" if method == "dense" else "단어도 함께 찾기"
        raise ValueError("이 단계에서 쓸 수 없는 추천 설정이에요.")
    if isinstance(choice, data_versions.VersionRef):
        module = {"parse": pdf_catalog, "chunking": chunk_catalog, "embed": embedding_catalog,
                  "retrieval": search_catalog}.get(stage)
        if module is None:
            raise ValueError("이 단계는 저장된 데이터 버전을 선택할 수 없습니다.")
        row = next((item for item in module.catalog_records(owner) if item["kind"] == choice.kind
                    and item["record_id"] == choice.record_id and item["status"] == "done"
                    and (stage != "parse" or not choice.filename or item["filename"] == choice.filename)), None)
        if row is None:
            raise NoResultFound("선택한 데이터 버전을 찾을 수 없습니다.")
        if stage == "retrieval":
            result = search_catalog.result(owner, choice)
            return SearchSetting.model_validate({**result["settings"], "method": row["method"]}).model_dump(), row["alias"]
        config = row.get({"parse": "parse", "chunking": "chunking", "embed": "embed"}[stage])
        if not config:
            raise ValueError("단일 단계 설정을 확인할 수 없는 버전입니다.")
        return config, row["alias"]
    by_id = by_id if by_id is not None else {setting["setting_id"]: setting for setting in settings()}
    setting = by_id.get(choice)
    if setting is None:
        raise NoResultFound("저장한 설정을 찾을 수 없습니다.")
    if setting["stage"] != stage:
        raise ValueError("다른 단계에서 저장한 설정입니다.")
    return setting["config"], setting["name"]


def create_comparison(req: Comparison, owner: str, key: str | None) -> dict:
    by_id = {setting["setting_id"]: setting for setting in settings()}
    base = baseline_config()
    model = req.model.strip() or base.generation.params.get("model") or get_settings().openai_model
    generation = {"op": req.provider, "params": {**base.generation.params,
                                                 "model": model if req.provider == "openai" else "mock"}}
    alternatives: list[tuple[PipelineConfig, dict[str, str]]] = []
    for choices in (req.a, {**req.a, **req.b}):
        selected: dict[str, dict] = {}
        names = dict.fromkeys(STAGES, "팀 기본 설정")
        names["answer"] = "Mock 테스트 답변" if req.provider == "mock" else "OpenAI 답변"
        for stage, setting_id in choices.items():
            if setting_id is None:
                continue
            selected[stage], names[stage] = selection_config(stage, setting_id, owner, by_id)
        selected.setdefault("answer", {"generation": generation})
        cfg = _assemble(base, selected)
        _check_answer_model(cfg)
        alternatives.append((cfg, names))
    if alternatives[0][0].config_hash() == alternatives[1][0].config_hash():
        raise ValueError("A와 B에서 비교할 설정을 하나 이상 다르게 골라 주세요.")
    requires_openai = any(cfg.generation.op == "openai" or any(ix.embedder and ix.embedder.op == "openai" for ix in cfg.indexes)
                          for cfg, _ in alternatives)
    if requires_openai and not (key or get_settings().openai_api_key):
        raise ValueError("접속 설정에 OpenAI API 키를 입력하세요.")
    browser_key = bool(requires_openai and key)
    title = req.name.strip() or req.questions[0][:60]
    experiments, jobs = [], []
    with db.transaction():
        for label, (cfg, _) in zip(("A", "B"), alternatives):
            exp_id = runner.create_experiment(f"{title} · {label}", owner, cfg, "직접 입력",
                                              questions=req.questions, parent_experiment_id=experiments[0] if experiments else None)
            experiments.append(exp_id)
        for position, (exp_id, (cfg, names)) in enumerate(zip(experiments, alternatives)):
            notes = {"questions": req.questions, "repeats": 1, "generate": True,
                     "comparison": {"peer": experiments[1 - position], "position": position,
                                    "settings": names, "browser_key": browser_key, "provider": cfg.generation.op}}
            db.execute(update(Experiment).where(Experiment.experiment_id == exp_id).values(notes=notes))
            if not browser_key:
                jobs.append(runner.queue_experiment(exp_id, owner))
    return {"experiments": experiments, "job_ids": jobs, "browser_key": browser_key}


def comparison_pair(exp_id: str) -> list[str]:
    """A/B 비교 실험 하나 → [A, B] 실험 ID. 개인 키로 실행하는 비교가 아니면 ValueError."""
    experiment = runner.get_experiment(exp_id)
    comparison = (experiment["notes"] or {}).get("comparison", {})
    if not comparison.get("browser_key"):
        raise ValueError("브라우저 키로 실행하는 비교 실험을 선택하세요.")
    pair = [exp_id, comparison["peer"]]
    runner.get_experiment(comparison["peer"])
    return pair if comparison["position"] == 0 else pair[::-1]


def run_with_key(experiments: list[str], key: str) -> None:
    # The key lives only in the request task. The paired setup and results live in SQLite.
    with db.operation_lock("comparisons", experiments[0]) as acquired:
        if not acquired:
            return
        for exp_id in experiments:
            if runner.get_experiment(exp_id)["status"] != ExperimentStatus.CREATED:
                continue
            try:
                runner.run_experiment(exp_id, openai_api_key=key)
            except Exception:  # noqa: BLE001 - 실패는 그 실험에 기록된다. 다른 쪽 실험은 이어서 실행한다
                logger.exception("비교 실험 %s 실행에 실패했습니다", exp_id)
