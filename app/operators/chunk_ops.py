"""청킹 연산자 (slot="chunk").

청킹 계층 하나 = 연산자 목록. 첫 연산자는 문서 전체 구간(또는 부모 청크 구간들)을 받고,
각 연산자는 구간을 더 잘게 나누거나(경계·분할) 합친다(병합). 구간은 절대 서로의 경계를 넘지 않는다.
즉 "경계로 자르기"를 먼저 두면 그 뒤의 크기 분할은 경계 안에서만 일어난다."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.chunking.chunkers import length_fn, recursive_unit_spans, unit_fixed_spans
from app.core.chunking.stream import DocStream, segment_scope, segments_for_span
from app.operators import operator
from app.schemas.models import TableReference

DEFAULT_SEPARATORS = ["\n\n", "\n", ". ", " ", ""]
Unit = Literal["chars", "tokens"]


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    parent: str | None = None   # 부모 청크 ID (자식 계층일 때)
    table: TableReference | None = None
    preserve_as_group: bool = False  # Keep a whole table and its adjoining prose in this level.


@dataclass
class ChunkContext:
    stream: DocStream

    @property
    def text(self) -> str:
        return self.stream.text


def _cut(spans: list[Span], points: list[int]) -> list[Span]:
    """각 구간을 그 안에 들어오는 지점들에서 자른다."""
    pts = sorted(set(points))
    out: list[Span] = []
    for sp in spans:
        inner = [p for p in pts if sp.start < p < sp.end]
        bounds = [sp.start, *inner, sp.end]
        out.extend(replace(sp, start=a, end=b) for a, b in zip(bounds, bounds[1:]) if b > a)
    return out


# ---------------------------------------------------------------------------
# 경계로 자르기
# ---------------------------------------------------------------------------
class SectionSplitParams(BaseModel):
    depth: int = Field(0, ge=0, le=6, title="목차 깊이",
                       description="0이면 가장 깊은 섹션마다 나눕니다. 1은 최상위 장, 2는 그 아래 절을 기준으로 합니다. "
                                   "그보다 큰 값은 더 깊은 목차를 따릅니다.")


@operator("chunk", "split_sections", "섹션(목차) 경계로 자르기", SectionSplitParams,
          "목차 섹션이 바뀌는 곳에서 자릅니다. 깊이를 정하면 그 깊이까지만 봅니다.")
def split_sections(spans: list[Span], p: SectionSplitParams, ctx: ChunkContext) -> list[Span]:
    points, prev = [], None
    for start, path in zip(ctx.stream.section_starts, ctx.stream.section_paths or [[]] * len(ctx.stream.section_starts)):
        key = tuple(path[:p.depth]) if p.depth else tuple(path)
        if key != prev:
            points.append(start)
            prev = key
    return _cut(spans, points)


@operator("chunk", "split_pages", "쪽 경계로 자르기", None, "PDF 쪽이 바뀌는 곳에서 자릅니다.")
def split_pages(spans: list[Span], p: BaseModel, ctx: ChunkContext) -> list[Span]:
    return _cut(spans, list(ctx.stream.page_starts.values()))


@operator("chunk", "split_model_blocks", "모델 블록 경계로 자르기", None,
          "본문에서 적용 모델(예: 'MFC-A100DW' 단락)이 바뀌는 곳에서 자릅니다. 모델별 절차가 섞이지 않습니다.")
def split_model_blocks(spans: list[Span], p: BaseModel, ctx: ChunkContext) -> list[Span]:
    out: list[Span] = []
    for sp in spans:
        cuts, prev = [], None
        for seg in ctx.stream.segments:
            if sp.start <= seg.start < sp.end:
                key = (tuple(seg.models), seg.basis)
                if prev is not None and key != prev and seg.start > (cuts[-1] if cuts else sp.start):
                    cuts.append(seg.start)
                prev = key
        out.extend(_cut([sp], cuts))
    return out


class RegexParams(BaseModel):
    pattern: str = Field(r"^\d+\. ", title="정규식", description="일치하는 곳 앞에서 자릅니다 (여러 줄 모드). 예: 절차 번호 ^\\d+\\. ")

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, v: str) -> str:
        try:
            re.compile(v, re.M)
        except re.error as exc:
            raise ValueError(f"정규식 오류: {exc}") from None
        if not v:
            raise ValueError("정규식을 입력하세요")
        return v


@operator("chunk", "split_regex", "정규식 위치에서 자르기", RegexParams,
          "본문에서 정규식이 일치하는 곳마다 자릅니다 (예: 절차 번호, 제목 줄).")
def split_regex(spans: list[Span], p: RegexParams, ctx: ChunkContext) -> list[Span]:
    rx = re.compile(p.pattern, re.M)
    return _cut(spans, [m.start() for sp in spans for m in rx.finditer(ctx.text, sp.start, sp.end)])


# ---------------------------------------------------------------------------
# 크기로 나누기
# ---------------------------------------------------------------------------
class SizeParams(BaseModel):
    size: int = Field(600, ge=1, le=20000, title="크기", description="청크 최대 크기 (단위 기준)")
    overlap: int = Field(100, ge=0, title="겹침", description="이웃 청크와 겹칠 양. 크기보다 작아야 합니다.")
    unit: Unit = Field("chars", title="단위", description="chars는 문자 수, tokens는 단어와 기호로 추정한 토큰 수입니다.")

    @model_validator(mode="after")
    def _overlap(self):
        if self.overlap >= self.size:
            raise ValueError("겹침은 크기보다 작아야 합니다")
        return self


@operator("chunk", "fixed", "고정 길이로 나누기", SizeParams, "크기마다 기계적으로 자릅니다. 문장 중간에서 잘릴 수 있습니다.")
def fixed(spans: list[Span], p: SizeParams, ctx: ChunkContext) -> list[Span]:
    return [replace(sp, start=a, end=b) for sp in spans
            for a, b in unit_fixed_spans(ctx.text, sp.start, sp.end, p.size, p.overlap, p.unit)]


class RecursiveParams(SizeParams):
    separators: list[str] = Field(default_factory=lambda: list(DEFAULT_SEPARATORS), title="구분자",
                                  description="큰 것부터 차례로 시도합니다. 빈 문자열 \"\" 은 '그래도 크면 고정 길이로'.")
    regex: bool = Field(False, title="구분자를 정규식으로", description="켜면 구분자를 정규식으로 해석합니다 (예: 다\\.\\s).")

    @model_validator(mode="after")
    def _regex_ok(self):
        if self.regex:
            for sep in self.separators:
                if sep:
                    try:
                        re.compile(sep, re.M)
                    except re.error as exc:
                        raise ValueError(f"구분자 정규식 {sep!r} 오류: {exc}") from None
        return self


@operator("chunk", "recursive", "구분자로 재귀 분할", RecursiveParams,
          "큰 구분자부터 시도해 크기 이하 조각으로 나눈 뒤, 이웃 조각을 크기까지 다시 합칩니다.")
def recursive(spans: list[Span], p: RecursiveParams, ctx: ChunkContext) -> list[Span]:
    return [replace(sp, start=a, end=b) for sp in spans
            for a, b in recursive_unit_spans(ctx.text, sp.start, sp.end, p.size, p.overlap, p.separators,
                                             p.unit, p.regex)]


SENTENCE_END = r"(?<=[.!?。])\s+|(?<=다\.)|\n+"


class SentenceParams(SizeParams):
    overlap: int = Field(0, ge=0, title="겹침", description="이웃 청크와 겹칠 양. 크기보다 작아야 합니다.")
    pattern: str = Field(SENTENCE_END, title="문장 끝 정규식", description="문장이 끝나는 곳. 기본값은 마침표·물음표·'다.'·줄바꿈.")


@operator("chunk", "sentences", "문장 단위로 묶기", SentenceParams,
          "문장으로 나눈 뒤 크기를 넘지 않게 이어 붙입니다. 문장 중간에서 잘리지 않습니다 (한 문장이 크기보다 길 때만 예외).")
def sentences(spans: list[Span], p: SentenceParams, ctx: ChunkContext) -> list[Span]:
    return [replace(sp, start=a, end=b) for sp in spans
            for a, b in recursive_unit_spans(ctx.text, sp.start, sp.end, p.size, p.overlap, [p.pattern, ""],
                                             p.unit, regex=True)]


# ---------------------------------------------------------------------------
# 합치기
# ---------------------------------------------------------------------------
class MergeParams(BaseModel):
    min_size: int = Field(80, ge=1, le=20000, title="최소 크기", description="이보다 작은 청크는 바로 앞(없으면 뒤) 청크에 붙입니다.")
    max_size: int = Field(0, ge=0, le=40000, title="합친 뒤 최대 크기", description="0이면 크기를 제한하지 않습니다. 제한을 넘으면 합치지 않습니다.")
    unit: Unit = Field("chars", title="단위")


@operator("chunk", "merge_small", "작은 청크 병합", MergeParams,
          "그림 라벨·짧은 제목만 남은 조각을 이웃 청크와 합칩니다. 같은 부모·섹션·모델·조건 안에서 이어진 구간끼리만 합칩니다.")
def merge_small(spans: list[Span], p: MergeParams, ctx: ChunkContext) -> list[Span]:
    length = length_fn(ctx.text, p.unit)
    out: list[Span] = []
    for sp in spans:
        prev = out[-1] if out else None
        joinable = prev is not None and prev.parent == sp.parent and prev.end >= sp.start
        if joinable:
            joinable = len({segment_scope(segment) for segment in
                            segments_for_span(ctx.stream, prev.start, sp.end)}) == 1
        fits = lambda a, b: not p.max_size or length(a, b) <= p.max_size  # noqa: E731
        if joinable and length(sp.start, sp.end) < p.min_size and fits(prev.start, sp.end):
            out[-1] = replace(prev, end=sp.end)
        elif joinable and length(prev.start, prev.end) < p.min_size and fits(prev.start, sp.end):
            out[-1] = replace(prev, end=sp.end)
        else:
            out.append(sp)
    return out
