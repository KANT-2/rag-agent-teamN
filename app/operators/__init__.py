"""기법(연산자) 등록부.

파이프라인 골격은 고정이고(파싱 → 청킹 계층 → 인덱스 → 검색 단계 → 후처리 → 문맥 → 생성),
각 칸(slot)에는 여기 등록된 연산자를 골라 순서대로 쌓는다. 설정에는 {"op": 이름, "params": {...}} 로 적는다.

새 기법 추가 = 이 패키지에 파이썬 파일을 하나 만들고 @operator 로 등록한다 ('_' 로 시작하는 파일은 연산자 파일이 아니다).
테스트처럼 잠시만 등록하려면 `with registered(Operator(...)):`, 직접 넣고 빼려면 register / unregister.
등록만 하면 다음이 자동으로 따라온다.
- 웹 화면: /api/operators 가 목록과 Params JSON Schema 를 내려주고, 화면이 폼을 그린다
  (Field 의 title → 라벨, description → 도움말, ge/le → 입력 범위).
- 검증: 설정을 읽을 때 Params 로 값을 검사하고 기본값을 채운다 (해시도 채운 값으로 계산).
- Trace·캐시: 실행기가 연산자 호출마다 단계를 기록하고, (연산자, 파라미터, 입력)으로 캐시 키를 만든다.

칸별 함수 형태 (같은 칸의 연산자는 같은 형태라서 바꿔 끼우거나 순서대로 쌓을 수 있다)
    parse     : fn(pdf_path, p, ctx) -> (Document, list[DocumentPage])
    stream    : fn(document, pages, p) -> DocStream
    chunk     : fn(spans: list[Span], p, ctx: ChunkContext) -> list[Span]           (목록)
    represent : fn(units: list[Chunk], p, ctx: BuildContext) -> list[str]
    embed     : fn(p, ctx) -> Embedder (embed_passages / embed_query)
    query     : fn(q: SearchQuery, p, ctx: QueryContext) -> SearchQuery            (목록)
    retrieve  : fn(q, p, ctx: QueryContext) -> list[SearchResult]
    fuse      : fn(lists: dict[str, list[SearchResult]], p, ctx) -> list[SearchResult]
    post      : fn(hits, p, ctx: QueryContext) -> list[SearchResult]                (목록)
    context   : fn(hits, p, ctx) -> (list[ContextRecord], list[ExcludedChunk])
    prompt    : fn(question, records, p, ctx) -> (messages, labels)
    generate  : fn(messages, p, ctx) -> {"text", "input_tokens", "output_tokens", ...}
    validate  : fn(answer, labels, records, p, ctx) -> ValidationReport              (목록)

예)
    class Params(BaseModel):
        window: int = Field(1, ge=0, le=5, title="앞뒤 청크 수")

    @operator(slot="post", name="expand_neighbors", label="이웃 청크로 확장", params=Params)
    def expand_neighbors(hits, p, ctx):
        ...
"""
from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import RLock
from typing import Any, Callable, Literal

from pydantic import BaseModel, ValidationError

from sqlalchemy.exc import NoResultFound
from app.schemas.errors import readable_errors

SLOTS: dict[str, dict[str, str]] = {
    "parse": {"label": "파싱", "help": "PDF 에서 쪽마다 텍스트를 뽑습니다."},
    "stream": {"label": "문서 처리 정책", "help": "본문 포함 여부와 범위 해석을 선택합니다."},
    "chunk": {"label": "청킹 단계", "help": "구간 목록을 받아 더 잘게 나누거나 합칩니다. 위에서부터 차례로 적용합니다."},
    "represent": {"label": "인덱스 표현", "help": "청크를 어떤 텍스트로 색인할지 정합니다 (임베딩·BM25 입력)."},
    "embed": {"label": "임베딩", "help": "텍스트를 벡터로 바꿉니다. 같은 인덱스의 질문도 같은 방법으로 바꿉니다."},
    "query": {"label": "질문 처리", "help": "질문을 다듬고 모델명 같은 정보를 뽑습니다. 위에서부터 차례로 적용합니다."},
    "retrieve": {"label": "검색기", "help": "질문으로 청크를 찾아 점수를 매깁니다."},
    "fuse": {"label": "융합", "help": "한 검색 단계 안의 여러 검색기 결과를 하나로 합칩니다."},
    "post": {"label": "후처리", "help": "검색 결과를 다시 정렬·확장·정리합니다. 위에서부터 차례로 적용합니다."},
    "context": {"label": "문맥 구성", "help": "검색 결과 중 LLM 에 넣을 근거를 고릅니다."},
    "prompt": {"label": "프롬프트", "help": "질문과 근거로 LLM 메시지를 만듭니다."},
    "generate": {"label": "답변 생성", "help": "LLM 을 불러 답변을 만듭니다."},
    "validate": {"label": "검증", "help": "답변의 인용·근거를 확인합니다."},
}


ResultLevel = Literal["keep", "parent", "mixed"]


class NoParams(BaseModel):
    pass


@dataclass
class Operator:
    slot: str
    name: str
    label: str
    params: type[BaseModel]
    fn: Callable[..., Any]
    description: str = ""
    # 캐시 정책 이름 (CacheConfig 필드). None 이면 캐시하지 않음. 검색·후처리·생성 칸은 실행기가 호출 전체를
    # 캐시하고, 인덱스 표현 칸(청크마다 결과가 따로)은 연산자가 ctx.cached(정책 이름, …) 로 직접 캐시한다.
    cache: str | None = None
    trace_name: str | None = None   # Trace 단계 이름 (없으면 연산자 이름)
    cache_key: Callable[..., Any] | None = None  # (입력…, params, ctx) → 키 재료. 없으면 실행기가 만든다
    # 설정 검사·화면·실행기가 연산자 이름 대신 보는 성질
    needs_embedding: bool = False   # retrieve: 임베딩이 있는 인덱스에서만 쓸 수 있음
    result_level: ResultLevel = "keep"  # post: 결과 계층을 그대로 둠 / 부모 계층으로 바꿈 / 여러 계층이 섞임
    warmup: Callable[[Any, Any], None] | None = None  # (params, 인덱스) → 측정 전에 모델·통계를 미리 불러오기
    # 결과가 실행 키·주소(OpenAI 호환 API 범위)에 따라 달라질 수 있음 → 실행기가 캐시 키에 범위를 넣는다.
    # 파라미터에 따라 다르면 (params) → bool 함수 (예: 공급자를 고르는 요약 연산자)
    provider_scoped: bool | Callable[[Any], bool] = False

    def parse(self, params: dict[str, Any] | None) -> BaseModel:
        return self.params.model_validate(params or {})

    def is_provider_scoped(self, params: BaseModel) -> bool:
        return self.provider_scoped(params) if callable(self.provider_scoped) else self.provider_scoped


_REGISTRY: dict[tuple[str, str], Operator] = {}
_loaded = False
_loading = False
_registry_lock = RLock()


def register(op: Operator) -> Operator:
    """연산자를 등록부에 넣는다. 같은 칸·이름에 다른 함수가 이미 있으면 ValueError."""
    if op.slot not in SLOTS:
        raise ValueError(f"알 수 없는 칸 {op.slot} (가능: {', '.join(SLOTS)})")
    key = (op.slot, op.name)
    with _registry_lock:
        if key in _REGISTRY and _REGISTRY[key].fn is not op.fn:
            raise ValueError(f"연산자 {op.slot}.{op.name} 가 이미 등록되어 있습니다")
        _REGISTRY[key] = op
    return op


def unregister(slot: str, name: str) -> None:
    """등록을 지운다 (없으면 아무 일도 하지 않음)."""
    with _registry_lock:
        _REGISTRY.pop((slot, name), None)


@contextmanager
def registered(op: Operator) -> Iterator[Operator]:
    """with 블록 안에서만 op 를 등록해 둔다 (테스트용). 같은 이름의 기존 연산자는 블록이 끝나면 되돌린다."""
    _load_all()
    key = (op.slot, op.name)
    with _registry_lock:
        previous = _REGISTRY.pop(key, None)
    register(op)
    try:
        yield op
    finally:
        with _registry_lock:
            _REGISTRY.pop(key, None)
            if previous is not None:
                _REGISTRY[key] = previous


def operator(slot: str, name: str, label: str, params: type[BaseModel] | None = None, description: str = "",
             cache: str | None = None, trace_name: str | None = None,
             cache_key: Callable[..., Any] | None = None, *, needs_embedding: bool = False,
             result_level: ResultLevel = "keep", warmup: Callable[[Any, Any], None] | None = None,
             provider_scoped: bool | Callable[[Any], bool] = False) -> Callable:
    """함수를 연산자로 등록하는 데코레이터."""
    if slot not in SLOTS:
        raise ValueError(f"알 수 없는 칸 {slot} (가능: {', '.join(SLOTS)})")

    def deco(fn: Callable) -> Callable:
        register(Operator(slot, name, label, params or NoParams, fn,
                          description or (fn.__doc__ or "").strip().split("\n")[0], cache, trace_name,
                          cache_key, needs_embedding, result_level, warmup, provider_scoped))
        return fn

    return deco


def _load_all() -> None:
    """이 패키지의 모든 모듈을 불러와 @operator 등록을 실행한다 (새 파일을 두기만 하면 등록된다).
    '_' 로 시작하는 모듈은 연산자 파일이 아니다. 다른 스레드는 다 불러올 때까지 기다린다."""
    global _loaded, _loading
    if _loaded:
        return
    with _registry_lock:
        if _loaded:
            return
        if _loading:  # 연산자 모듈이 불러오는 도중에 등록부를 조회함 — 반쯤 찬 등록부를 돌려주지 않는다
            raise RuntimeError("연산자 모듈을 불러오는 중에는 등록부를 조회할 수 없습니다 (모듈 최상위에서 get·catalog 호출 금지)")
        _loading = True
        try:
            for mod in pkgutil.iter_modules(__path__):
                if not mod.name.startswith("_"):
                    importlib.import_module(f"{__name__}.{mod.name}")
            _loaded = True
        finally:
            _loading = False


def get(slot: str, name: str) -> Operator:
    _load_all()
    try:
        return _REGISTRY[(slot, name)]
    except KeyError:
        names = ", ".join(sorted(n for s, n in _REGISTRY if s == slot))
        raise NoResultFound(f"{SLOTS[slot]['label']}에 '{name}' 연산자가 없습니다 (가능: {names})") from None


def normalize_params(slot: str, name: str, params: dict[str, Any] | None) -> dict[str, Any]:
    """파라미터 검사 + 기본값 채우기. 잘못되면 읽기 쉬운 ValueError."""
    op = get(slot, name)
    try:
        return op.parse(params).model_dump(mode="json")
    except ValidationError as exc:
        raise ValueError(f"{op.label}({name}) 설정 오류 — " + "; ".join(readable_errors(exc, op.params))) from None


def slots() -> list[dict[str, Any]]:
    return [{"slot": k, **v} for k, v in SLOTS.items()]


def catalog() -> list[dict[str, Any]]:
    """화면용: 칸별 연산자 목록과 파라미터 스키마."""
    _load_all()
    out = []
    for (slot, name), op in sorted(_REGISTRY.items()):
        out.append({"slot": slot, "name": name, "label": op.label, "description": op.description,
                    "cache": op.cache, "needs_embedding": op.needs_embedding, "result_level": op.result_level,
                    "schema": op.params.model_json_schema()})
    return out
