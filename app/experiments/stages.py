"""Editable steps shared by hands-on work and saved comparison settings."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app import operators
from app.config import PipelineConfig, QueryEmbeddingConfig, Step

OnlineStage = Literal["query", "query_embedding", "dense", "bm25", "fusion", "rerank",
                      "context", "prompt", "generation", "validation"]


@dataclass(frozen=True)
class Stage:
    key: str
    label: str
    help: str
    kind: str = "step"
    slot: str = ""
    choices: tuple[str, ...] = ()


WORKFLOW = (
    Stage("parse", "파싱", "PDF에서 본문과 표를 읽습니다.", slot="parse"),
    Stage("chunking", "청킹", "파싱한 본문을 검색에 쓸 조각으로 나눕니다.", "chunking"),
    Stage("embed", "문서 임베딩·색인", "청킹한 내용의 벡터를 만들고 검색 인덱스에 저장합니다.", slot="embed"),
    Stage("query", "질문 처리", "질문을 정리하고 대상 모델을 찾습니다.", "list", "query"),
    Stage("query_embedding", "질문 임베딩", "색인과 같은 모델로 질문 벡터를 만듭니다. 질문에 붙이는 텍스트를 바꿀 수 있습니다.", "fields"),
    Stage("dense", "벡터 검색", "질문 벡터와 가까운 청크를 찾습니다.", "optional", "retrieve", ("dense",)),
    Stage("bm25", "BM25 검색", "처리한 질문의 단어와 맞는 청크를 찾습니다.", "optional", "retrieve", ("bm25",)),
    Stage("fusion", "결과 합치기", "두 검색 결과를 받아 하나의 순위로 합칩니다.", "fusion", "fuse"),
    Stage("rerank", "재정렬", "합친 결과의 순서를 다시 정합니다.", "optional", "post", ("rerank", "mmr")),
    Stage("context", "문맥 구성", "재정렬한 결과 중 답변에 전달할 근거를 고릅니다.", slot="context"),
    Stage("prompt", "프롬프트 작성", "질문과 근거를 모델에 전달할 메시지로 만듭니다.", slot="prompt"),
    Stage("generation", "답변 생성", "프롬프트를 모델에 보내 답변을 받습니다.", slot="generate"),
    Stage("validation", "인용 검증", "답변에 쓰인 인용을 문맥과 대조합니다.", "list", "validate"),
)
BY_KEY = {stage.key: stage for stage in WORKFLOW}
OFFLINE = ("parse", "chunking", "embed")
ONLINE = tuple(stage.key for stage in WORKFLOW if stage.key not in OFFLINE)


class StepList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[Step] = Field(max_length=20)


class OptionalStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: Step | None


class FusionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: Step
    top_k: int = Field(10, ge=1, le=500, title="합친 결과 개수")


def _step(meta: Stage, step: Step) -> dict:
    if meta.choices and step.op not in meta.choices:
        raise ValueError(f"{meta.label}에서 사용할 수 없는 연산자입니다.")
    params = operators.normalize_params(meta.slot, step.op, step.params)
    if meta.slot == "retrieve":
        params.pop("index", None)
    return {"op": step.op, "params": params}


def normalize(stage: str, config: dict) -> dict:
    meta = BY_KEY[stage]
    if meta.kind == "list":
        return {"steps": [_step(meta, step) for step in StepList.model_validate(config).steps]}
    if meta.kind == "optional":
        step = OptionalStep.model_validate(config).step
        return {"step": _step(meta, step) if step is not None else None}
    if meta.kind == "fields":
        return QueryEmbeddingConfig.model_validate(config).model_dump()
    if meta.kind == "fusion":
        fusion = FusionSettings.model_validate(config)
        return {"step": _step(meta, fusion.step), "top_k": fusion.top_k}
    value = _step(meta, Step.model_validate(config))
    if stage == "generation" and value["op"] == "openai" and not value["params"].get("model"):
        raise ValueError("OpenAI 답변 모델 이름을 입력하세요.")
    return value


def apply(data: dict, settings: dict[str, dict]) -> dict:
    """Apply individual steps after the compatibility settings have been resolved."""
    for key in ("context", "prompt", "generation"):
        if key in settings:
            data[key] = settings[key]
    for key in ("query", "validation"):
        if key in settings:
            data[key] = settings[key]["steps"]
    if "query_embedding" in settings:
        config = QueryEmbeddingConfig.model_validate(settings["query_embedding"])
        data["query_embedding"] = config.model_dump() if config.model_dump(exclude_defaults=True) else None
    if "rerank" in settings:
        current = [step for step in data["post"] if step["op"] not in ("rerank", "mmr")]
        chosen = settings["rerank"]["step"]
        data["post"] = [chosen, *current] if chosen else current

    if not any(key in settings for key in ("dense", "bm25", "fusion")):
        return data
    search = data["retrieval"][-1]
    index = search["retrievers"][0]["params"]["index"]
    retrievers = {step["op"]: step for step in search["retrievers"]}
    fusion = settings.get("fusion")
    for key in ("dense", "bm25"):
        if key in settings:
            step = settings[key]["step"]
            if step is None:
                retrievers.pop(key, None)
            else:
                retrievers[key] = {"op": step["op"], "params": {**step["params"], "index": index}}
        elif fusion and key not in retrievers:
            retrievers[key] = {"op": key, "params": {"index": index, "top_k": 30}}
    if not retrievers:
        raise ValueError("벡터 검색과 BM25 검색 중 하나는 켜세요.")
    search["retrievers"] = list(retrievers.values())
    if fusion and len(retrievers) > 1:
        search["fuse"], search["top_k"] = fusion["step"], fusion["top_k"]
    elif fusion:
        search["fuse"], search["top_k"] = None, fusion["top_k"]
    else:
        search["fuse"] = (search["fuse"] or {"op": "rrf"}) if len(retrievers) > 1 else None
    return data


def templates(base: PipelineConfig) -> list[dict]:
    raw = base.model_dump()
    defaults = {
        "parse": raw["parse"], "chunking": raw["chunking"],
        "embed": {"op": "hash", "params": {"dim": 256}},
        "query": {"steps": raw["query"]},
        "query_embedding": QueryEmbeddingConfig().model_dump(),
        "dense": {"step": {"op": "dense", "params": {"top_k": 30}}},
        "bm25": {"step": {"op": "bm25", "params": {"top_k": 30}}},
        "fusion": {"step": {"op": "rrf"}, "top_k": 10},
        "rerank": {"step": {"op": "mmr"}},
        "context": raw["context"], "prompt": raw["prompt"],
        "generation": {"op": "mock", "params": {"model": "mock"}},
        "validation": {"steps": raw["validation"]},
    }
    schemas = {
        "query_embedding": QueryEmbeddingConfig.model_json_schema(),
        "fusion": {"properties": {"top_k": FusionSettings.model_json_schema()["properties"]["top_k"]}},
    }
    return [{**asdict(meta), "config": defaults[meta.key], "schema": schemas.get(meta.key)}
            for meta in WORKFLOW]
