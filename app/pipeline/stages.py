"""단계별 RAG 작업(workbench)과 저장된 단계 설정이 함께 쓰는 단계 정의.

여기 WORKFLOW 가 '단계' 의 유일한 정의다. 단계마다
  key      저장·API·화면에서 쓰는 이름
  slot     편집하는 연산자 칸 (app/operators.SLOTS)
  kind     설정 모양: step(연산자 하나) / list(연산자 목록) / optional(켜고 끄는 연산자 하나)
           / fusion(융합 연산자 + 개수) / fields(질문 임베딩 설정) / chunking(청킹 계층)
  after    결과를 받는 앞 단계 (실행 순서·무효화에 쓴다)
  choices  고를 수 있는 연산자 (비우면 칸의 모든 연산자)
파이프라인 설정(PipelineConfig)과의 대응은 apply() 가 맡는다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app import operators
from app.config import ChunkingSpec, PipelineConfig, QueryEmbeddingConfig, Step
from app.pipeline.presets import CANDIDATES, CROSS_ENCODER_OPS, default_online

StageKind = Literal["step", "list", "optional", "fusion", "fields", "chunking"]
OnlineStage = Literal["query", "query_embedding", "dense", "bm25", "fusion", "rerank",
                      "context", "prompt", "generation", "validation"]


@dataclass(frozen=True)
class Stage:
    key: str
    label: str
    help: str
    slot: str
    kind: StageKind = "step"
    after: tuple[str, ...] = ()
    choices: tuple[str, ...] = ()


WORKFLOW = (
    Stage("parse", "파싱", "PDF에서 본문과 표를 읽습니다.", slot="parse"),
    Stage("chunking", "청킹", "파싱한 본문을 검색에 쓸 조각으로 나눕니다.", slot="chunk", kind="chunking",
          after=("parse",)),
    Stage("embed", "문서 임베딩·색인", "청킹한 내용의 벡터를 만들고 검색 인덱스에 저장합니다.", slot="embed",
          after=("chunking",)),
    Stage("query", "질문 처리", "질문을 정리하고 대상 모델을 찾습니다.", slot="query", kind="list", after=("embed",)),
    Stage("query_embedding", "질문 임베딩",
          "색인과 같은 모델로 질문 벡터를 만듭니다. 질문에 붙이는 텍스트를 바꿀 수 있습니다.", slot="embed",
          kind="fields", after=("query",)),
    Stage("dense", "벡터 검색", "질문 벡터와 가까운 청크를 찾습니다.", slot="retrieve", kind="optional",
          after=("query_embedding",), choices=("dense",)),
    Stage("bm25", "BM25 검색", "처리한 질문의 단어와 맞는 청크를 찾습니다.", slot="retrieve", kind="optional",
          after=("query",), choices=("bm25",)),
    Stage("fusion", "결과 합치기", "두 검색 결과를 받아 하나의 순위로 합칩니다.", slot="fuse", kind="fusion",
          after=("dense", "bm25")),
    Stage("rerank", "재정렬", "합친 결과의 순서를 다시 정합니다.", slot="post", kind="optional", after=("fusion",),
          choices=(*CROSS_ENCODER_OPS, "mmr")),
    Stage("context", "문맥 구성", "재정렬한 결과 중 답변에 전달할 근거를 고릅니다.", slot="context", after=("rerank",)),
    Stage("prompt", "프롬프트 작성", "질문과 근거를 모델에 전달할 메시지로 만듭니다.", slot="prompt", after=("context",)),
    Stage("generation", "답변 생성", "저장한 단계 설정으로 질문 처리부터 인용 검증까지 실행합니다.",
          slot="generate", after=("prompt",)),
    Stage("validation", "인용 검증", "답변에 쓰인 인용을 문맥과 대조합니다.", slot="validate", kind="list",
          after=("generation",)),
)
BY_KEY = {stage.key: stage for stage in WORKFLOW}
OFFLINE = ("parse", "chunking", "embed")
ONLINE = tuple(stage.key for stage in WORKFLOW if stage.key not in OFFLINE)
RETRIEVAL = ("dense", "bm25", "fusion")  # 마지막 검색 단계 하나를 함께 이루는 단계


def downstream(stage: str) -> list[str]:
    """stage 결과를 (직접·간접으로) 받는 단계들, 실행 순서대로."""
    out: set[str] = set()
    for s in WORKFLOW:
        if any(a == stage or a in out for a in s.after):
            out.add(s.key)
    return [s.key for s in WORKFLOW if s.key in out]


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
    """화면에서 받은 단계 설정을 검사하고 기본값을 채운다."""
    meta = BY_KEY[stage]
    if meta.kind == "chunking":
        spec = ChunkingSpec.model_validate(config)
        if spec.stream is not None:
            spec.stream.params = operators.normalize_params("stream", spec.stream.op, spec.stream.params)
        for level in spec.levels:
            for step in level.steps:
                step.params = operators.normalize_params("chunk", step.op, step.params)
        return spec.model_dump()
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


def single_index_config(base: PipelineConfig, *, parse: dict | None = None, chunking: dict | None = None,
                        embedder: dict | None = None) -> dict:
    """기준 설정에서 파싱·청킹·임베딩만 바꾼 설정 dict. 인덱스는 마지막 청킹 계층의 것 하나로 줄이고,
    검색 단계는 그 구조에 맞는 기본값으로 맞춘다 (단계별 작업과 A/B 비교가 같은 규칙을 쓴다)."""
    data = base.model_dump()
    data["mode"] = "rag"
    data["parse"] = parse or data["parse"]
    data["chunking"] = chunking or data["chunking"]
    index = data["indexes"][-1]
    index["level"] = data["chunking"]["levels"][-1]["name"]
    if embedder is not None:
        index["embedder"] = embedder
    data["indexes"] = [index]
    data.update(default_online(data))
    return data


def apply(data: dict, settings: dict[str, dict]) -> dict:
    """검색 이후 단계 설정(settings: 단계 key → normalize() 결과)을 파이프라인 설정 dict 에 옮긴다.
    dense·bm25·fusion 은 마지막 검색 단계의 검색기·융합으로 옮긴다.
    rerank 는 기존 후처리 위치에서 교체하고, 기존 항목이 없을 때만 맨 앞에 추가한다."""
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
        current = []
        insertion = None
        for step in data["post"]:
            if step["op"] in BY_KEY["rerank"].choices:
                if insertion is None:
                    insertion = len(current)
            else:
                current.append(step)
        chosen = settings["rerank"]["step"]
        if chosen is not None:
            current.insert(insertion if insertion is not None else 0, chosen)
        data["post"] = current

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
            retrievers[key] = {"op": key, "params": {"index": index, "top_k": CANDIDATES}}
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
        "dense": {"step": {"op": "dense", "params": {"top_k": CANDIDATES}}},
        "bm25": {"step": {"op": "bm25", "params": {"top_k": CANDIDATES}}},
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
