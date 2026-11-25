"""파이프라인 설정 검사. PipelineConfig 를 만들 때마다 실행된다.

1. fill_params      : 칸마다 연산자를 등록부에서 찾아 파라미터를 검사하고 기본값을 채운다 (해시는 채운 값으로 계산).
2. check_references : 이름으로 잇는 부분(계층 within, 인덱스 level, 검색기 index, 검색 단계 scope, 후처리의 계층 변화)이
                      서로 맞물리는지 본다.
연산자 이름을 직접 비교하지 않는다. 연산자가 선언한 성질(needs_embedding, result_level)만 본다.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import ValidationError

from app import operators
from sqlalchemy.exc import NoResultFound

if TYPE_CHECKING:
    from app.config import PipelineConfig, Step


class ReferenceMismatch(ValueError):
    """이름으로 잇는 부분(계층·인덱스·검색 단계 범위·후처리 계층)이 서로 맞지 않음.
    인덱스 구조를 바꿔 끼울 때(presets.bind_to_index) 이 오류만 '검색 단계를 인덱스에 맞추면 되는 경우'로 본다."""


def _fail(msg: str) -> None:
    raise ValueError(msg)


def _mismatch(msg: str) -> None:
    raise ReferenceMismatch(msg)


def is_reference_mismatch(exc: ValidationError) -> bool:
    """설정 검사 오류가 모두 참조 불일치(ReferenceMismatch)인지."""
    errors = exc.errors(include_url=False)
    return bool(errors) and all(isinstance((e.get("ctx") or {}).get("error"), ReferenceMismatch) for e in errors)


def _fill(slot: str, step: "Step", where: str) -> None:
    try:
        step.params = operators.normalize_params(slot, step.op, step.params)
    except (NoResultFound, ValueError) as exc:
        _fail(f"{where}: {exc.args[0]}")


def fill_params(cfg: "PipelineConfig") -> None:
    _fill("parse", cfg.parse, "파싱")
    if cfg.chunking.stream is not None:
        _fill("stream", cfg.chunking.stream, "문서 처리 정책")
    for lv in cfg.chunking.levels:
        for j, st in enumerate(lv.steps, start=1):
            _fill("chunk", st, f"청킹 계층 '{lv.name}' {j}번째 단계")
    for ix in cfg.indexes:
        _fill("represent", ix.represent, f"인덱스 '{ix.name}' 표현")
        if ix.embedder is not None:
            _fill("embed", ix.embedder, f"인덱스 '{ix.name}' 임베딩")
    for j, st in enumerate(cfg.query, start=1):
        _fill("query", st, f"질문 처리 {j}번째")
    for stage in cfg.retrieval:
        for j, r in enumerate(stage.retrievers, start=1):
            _fill("retrieve", r, f"검색 단계 '{stage.name}' {j}번째 검색기")
        if stage.fuse is not None:
            _fill("fuse", stage.fuse, f"검색 단계 '{stage.name}' 융합")
    for j, st in enumerate(cfg.post, start=1):
        _fill("post", st, f"후처리 {j}번째")
    _fill("context", cfg.context, "문맥 구성")
    _fill("prompt", cfg.prompt, "프롬프트")
    _fill("generate", cfg.generation, "답변 생성")
    for j, st in enumerate(cfg.validation, start=1):
        _fill("validate", st, f"검증 {j}번째")


def _check_levels(cfg: "PipelineConfig") -> set[str]:
    levels: set[str] = set()
    for lv in cfg.chunking.levels:
        if lv.name in levels:
            _mismatch(f"청킹 계층 이름 '{lv.name}' 이 두 번 나옵니다")
        if lv.within is not None and lv.within not in levels:
            _mismatch(f"청킹 계층 '{lv.name}': 안에서 자를 계층 '{lv.within}' 이 앞에 없습니다")
        levels.add(lv.name)
    return levels


def _check_indexes(cfg: "PipelineConfig", levels: set[str]) -> None:
    seen: set[str] = set()
    for ix in cfg.indexes:
        if ix.name in seen:
            _mismatch(f"인덱스 이름 '{ix.name}' 이 두 번 나옵니다")
        if ix.level not in levels:
            _mismatch(f"인덱스 '{ix.name}': 청킹 계층 '{ix.level}' 이 없습니다 (있는 계층: {', '.join(levels)})")
        seen.add(ix.name)


def _check_retrieval(cfg: "PipelineConfig") -> str:
    """검색 단계끼리의 참조를 검사하고 마지막 단계의 결과 계층을 돌려준다."""
    indexes = {ix.name: ix for ix in cfg.indexes}
    ancestors = cfg.chunking.ancestors
    result_level: dict[str, str] = {}  # 단계 이름 → 결과 계층
    for stage in cfg.retrieval:
        where = f"검색 단계 '{stage.name}'"
        if stage.name in result_level:
            _mismatch(f"검색 단계 이름 '{stage.name}' 이 두 번 나옵니다")
        stage_levels = set()
        for j, r in enumerate(stage.retrievers, start=1):
            name = r.params.get("index")
            if name not in indexes:
                _mismatch(f"{where} {j}번째 검색기: 인덱스 '{name}' 이 없습니다 (있는 인덱스: {', '.join(indexes)})")
            if operators.get("retrieve", r.op).needs_embedding and indexes[name].embedder is None:
                _mismatch(f"{where}: 인덱스 '{name}' 은 임베딩이 없어서 벡터 검색을 쓸 수 없습니다 (BM25 를 쓰거나 임베딩을 고르세요)")
            stage_levels.add(indexes[name].level)
        if len(stage_levels) > 1:
            _mismatch(f"{where}: 한 단계의 검색기들은 같은 청킹 계층의 인덱스를 써야 합니다 ({', '.join(sorted(stage_levels))})")
        if len(stage.retrievers) > 1 and stage.fuse is None:
            _mismatch(f"{where}: 검색기가 둘 이상이면 융합 방법을 고르세요 (예: RRF)")
        level = stage_levels.pop()
        if stage.scope is not None:
            if stage.scope not in result_level:
                _mismatch(f"{where}: 범위로 쓸 단계 '{stage.scope}' 이 앞에 없습니다")
            scope_level = result_level[stage.scope]
            if not (scope_level == level or scope_level in ancestors(level) or level in ancestors(scope_level)):
                _mismatch(f"{where}: '{stage.scope}' 결과 계층({scope_level})과 이 단계 계층({level})이 부모·자식 관계가 아닙니다")
        result_level[stage.name] = level
    return result_level[cfg.retrieval[-1].name]


def _check_post(cfg: "PipelineConfig", level: str | None) -> None:
    """후처리가 결과 계층을 바꾸는 순서가 맞는지 본다 (부모로 확장하려면 지금 계층을 알아야 한다)."""
    for j, st in enumerate(cfg.post, start=1):
        effect = operators.get("post", st.op).result_level
        if effect == "parent":
            where = f"후처리 {j}번째 {operators.get('post', st.op).label}"
            if level is None:
                _mismatch(f"{where}: 앞에서 섹션·이웃 확장을 했으면 부모 계층을 알 수 없습니다")
            target = st.params.get("level") or cfg.level(level).within
            if not target or target not in cfg.chunking.ancestors(level):
                _mismatch(f"{where}: 결과 계층 '{level}' 의 부모 계층이 없습니다"
                      + (f" ('{target}' 은 부모가 아님)" if target else " — 청킹에 부모 계층을 추가하고 'within' 으로 잇으세요"))
            level = target
        elif effect == "mixed":
            level = None


def check_references(cfg: "PipelineConfig") -> None:
    levels = _check_levels(cfg)
    _check_indexes(cfg, levels)
    _check_post(cfg, _check_retrieval(cfg))


def check_pipeline(cfg: "PipelineConfig") -> None:
    """칸끼리 맞물리는지 검사하고 연산자 파라미터를 기본값까지 채운다. 잘못되면 어디가 왜 틀렸는지 알려 준다."""
    fill_params(cfg)
    check_references(cfg)
