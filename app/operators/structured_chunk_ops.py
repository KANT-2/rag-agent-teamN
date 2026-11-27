"""의미 블록 청킹, 적용 범위를 지키는 병합, 외부에서 정한 청크 직접 입력."""
from __future__ import annotations

import json
import re
from dataclasses import replace
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.chunking.chunkers import (
    has_chunk_content,
    length_fn,
    recursive_unit_spans,
)
from app.core.chunking.stream import segment_scope, segments_for_span
from app.operators import operator
from app.operators._input import input_schema
from app.operators.chunk_ops import ChunkContext, MergeParams, Span
from app.storage import input_blobs
from app.storage.input_blobs import InputRef

ATOMIC = {"table_row", "procedure", "warning", "error"}
SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


def scope(segment):
    return segment_scope(segment)


class StructuredParams(BaseModel):
    size: int = Field(900, ge=1, le=20000, title="목표 크기")
    unit: Literal["chars", "tokens"] = Field("chars", title="크기 단위")
    oversize: Literal["keep", "split"] = Field("keep", title="긴 표 행·절차",
                                               description="keep은 의미 단위를 보존해 목표 크기를 넘을 수 있고, split은 크기에 맞춰 나눕니다.")


@operator("chunk", "structured", "구조 단위 (표 행·절차)", StructuredParams,
          "구조 보존/직접 입력 파싱의 표 행·절차·경고를 묶어서 보존합니다. 섹션·모델·적용 조건 경계를 지킵니다.")
def structured(spans: list[Span], p: StructuredParams, ctx: ChunkContext) -> list[Span]:
    length = length_fn(ctx.text, p.unit)
    out = []
    for span in spans:
        pending = None
        key = None
        for segment in segments_for_span(ctx.stream, span.start, span.end):
            start, end = max(span.start, segment.start), min(span.end, segment.end)
            atomic = segment.kind in ATOMIC
            if pending is not None and (atomic or key != scope(segment) or length(pending.start, end) > p.size):
                out.append(pending)
                pending = None
            if atomic and p.oversize == "keep":
                out.append(replace(span, start=start, end=end))
                key = None
                continue
            pieces = recursive_unit_spans(ctx.text, start, end, p.size, 0, SEPARATORS, p.unit)
            for a, b in pieces:
                if pending is not None and not atomic and key == scope(segment) and length(pending.start, b) <= p.size:
                    pending = replace(pending, end=b)
                else:
                    if pending is not None:
                        out.append(pending)
                    pending = replace(span, start=a, end=b)
                key = scope(segment)
            if atomic and pending is not None:
                out.append(pending)
                pending = None
        if pending is not None:
            out.append(pending)
    return out


class ScopedMergeParams(MergeParams):
    same_page: bool = Field(True, title="같은 페이지 안에서 병합")
    protect_blocks: bool = Field(True, title="표 행·절차·경고 보존")


@operator("chunk", "merge_scoped", "범위를 지키는 작은 청크 병합", ScopedMergeParams,
          "같은 부모·섹션·적용 모델·조건의 작은 청크만 합칩니다. 페이지 경계와 표 행·절차도 선택해 보존합니다.")
def merge_scoped(spans: list[Span], p: ScopedMergeParams, ctx: ChunkContext) -> list[Span]:
    length = length_fn(ctx.text, p.unit)
    out: list[Span] = []
    for span in spans:
        previous = out[-1] if out else None
        join = previous is not None and previous.parent == span.parent and previous.end >= span.start
        if join:
            segments = segments_for_span(ctx.stream, previous.start, span.end)
            join = len({scope(segment) for segment in segments}) == 1
            join = join and (not p.same_page or len({segment.pdf_page for segment in segments}) == 1)
            join = join and (not p.protect_blocks or not any(segment.kind in ATOMIC for segment in segments))
        if (join and (length(span.start, span.end) < p.min_size or length(previous.start, previous.end) < p.min_size)
                and (not p.max_size or length(previous.start, span.end) <= p.max_size)):
            out[-1] = replace(previous, end=max(previous.end, span.end))
        else:
            out.append(span)
    return out


class OverlapParams(BaseModel):
    chars: int = Field(120, ge=0, le=2000, title="다음 청크에서 겹칠 최대 글자 수")


_END_SENTENCE = re.compile(r"(?<=[.!?。])(?=\s)")


@operator("chunk", "overlap_next", "같은 조건의 다음 원문과 겹치기", OverlapParams,
          "같은 쪽·섹션·모델·조건 안에서 다음 원문의 완결된 구간을 덧붙입니다. 표 행과 절차는 분리하지 않습니다.")
def overlap_next(spans: list[Span], p: OverlapParams, ctx: ChunkContext) -> list[Span]:
    if not p.chars or len(spans) < 2:
        return spans
    ordered = sorted(spans, key=lambda s: (s.start, s.end))
    result = list(ordered)
    for i, (left, right) in enumerate(pairwise(ordered)):
        if left.parent != right.parent or left.end != right.start:
            continue
        if not left.table and not has_chunk_content(ctx.text[left.start:left.end]):
            continue
        prior = segments_for_span(ctx.stream, left.start, left.end)
        following = segments_for_span(ctx.stream, right.start, right.end)
        if not prior or not following:
            continue
        scopes = {(s.pdf_page, segment_scope(s)) for s in [*prior, *following]}
        if len(scopes) != 1 or (left.table and right.table and left.table != right.table):
            continue
        limit = min(right.end, right.start + p.chars)
        end = right.start
        for segment in following:
            start, stop = max(segment.start, right.start), min(segment.end, right.end)
            if start >= limit:
                break
            if (right.table or segment.kind in ATOMIC) and (start != segment.start or stop != segment.end):
                break
            if stop <= limit:
                end = stop
                continue
            if not right.table and segment.kind == "paragraph":
                for match in _END_SENTENCE.finditer(ctx.text, start, min(limit + 1, stop)):
                    if match.start() <= limit:
                        end = match.start()
            break
        suffix = ctx.text[right.start:end].strip()
        if not suffix or (not right.table and not has_chunk_content(suffix)):
            continue
        if right.table:
            header = right.table.header.strip()
            # A repeated header on its own supplies no data; a row without its
            # source column labels would be ambiguous when appended to prose.
            if not header or header not in suffix:
                continue
            data = suffix.replace(header, "", 1).strip(" |:-\n\t")
            if not data or not any(ch.isalnum() for ch in data):
                continue
        result[i] = replace(left, end=end)
    return result


class ManualChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_file: str = Field(min_length=1)
    pdf_page: int = Field(ge=1)
    text: str | None = Field(None, min_length=1)
    start: int | None = Field(None, ge=0)
    end: int | None = Field(None, ge=1)
    occurrence: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def selector(self):
        if (self.start is None) != (self.end is None):
            raise ValueError("start와 end는 함께 입력하세요.")
        if self.start is not None and self.end <= self.start:
            raise ValueError("end는 start보다 커야 합니다.")
        if self.start is None and not (self.text or "").strip():
            raise ValueError("청크마다 text 또는 페이지 안의 start/end를 입력하세요.")
        return self


class ManualChunks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chunks: list[ManualChunk] = Field(min_length=1)


MANUAL_CHUNK_EXAMPLE = json.dumps({"chunks": [{"source_file": "laser_dcpl2508dw.pdf", "pdf_page": 630,
                                            "text": "파싱 결과에서 그대로 복사한 청크 본문"}]}, ensure_ascii=False, indent=2)


class ManualChunkParams(StructuredParams):
    content: str = Field("", title="조각 목록 (JSON)",
                         description="외부에서 선택한 본문을 chunks JSON으로 붙여 넣으세요. text는 파싱 본문과 정확히 일치해야 합니다. start/end는 페이지 시작 기준 0부터, end는 제외입니다.",
                         exclude_if=lambda value: value == "",
                         json_schema_extra={"x-widget": "json", "x-example": MANUAL_CHUNK_EXAMPLE,
                                            "x-json-schema": input_schema(ManualChunks), "x-stored-in": "content_ref"})
    content_ref: InputRef | None = Field(None, title="저장된 조각 목록", json_schema_extra={"x-hidden": True})
    keep_remaining: bool = Field(True, title="선택하지 않은 본문 유지",
                                description="켜면 나머지 본문도 구조 단위로 나눕니다. 끄면 입력한 청크만 남습니다.")

    unmatched_files: Literal["error", "keep"] = Field("error", title="파일명 불일치",
                                                       description="입력에 현재 PDF가 없을 때 중단하거나 자동 청킹을 유지합니다.")

    @model_validator(mode="after")
    def stored_content(self):
        # 붙여 넣은 원문은 검사 후 한 번만 저장하고 참조만 남긴다 (설정마다 원문이 복사되지 않게).
        if self.content.strip():
            ManualChunks.model_validate_json(self.content)
            self.content_ref = InputRef.model_validate(input_blobs.put(self.content))
            self.content = ""
        elif self.content_ref is not None:
            input_blobs.validate(self.content_ref, ManualChunks)
        return self

    def chunks_json(self) -> str:
        return input_blobs.get(self.content_ref) if self.content_ref is not None else ""


@operator("chunk", "manual", "직접 입력 (외부 조각 목록)", ManualChunkParams,
          "Luna 등 외부에서 정한 청크를 페이지·본문 또는 문자 범위로 입력합니다. 반복 본문은 occurrence(1부터)로 지정합니다.")
def manual_chunks(spans: list[Span], p: ManualChunkParams, ctx: ChunkContext) -> list[Span]:
    if p.content_ref is None:
        raise ValueError("조각 목록 JSON을 입력하세요.")
    entries = [entry for entry in ManualChunks.model_validate_json(p.chunks_json()).chunks
               if entry.source_file == ctx.stream.document.source_file]
    if not entries and p.unmatched_files == "error":
        raise ValueError(f"입력 JSON에 {ctx.stream.document.source_file}의 청크가 없습니다. source_file을 확인하세요.")
    selected: list[Span] = []
    starts = ctx.stream.page_starts
    for entry in entries:
        if entry.pdf_page not in starts:
            raise ValueError(f"{entry.source_file}: PDF {entry.pdf_page}쪽이 청킹 입력에 없습니다.")
        page_start = starts[entry.pdf_page]
        page_end = min((offset for number, offset in starts.items() if number > entry.pdf_page), default=len(ctx.text))
        if entry.start is not None:
            start, end = page_start + entry.start, page_start + entry.end
            if end > page_end or (entry.text is not None and ctx.text[start:end] != entry.text):
                raise ValueError(f"PDF {entry.pdf_page}쪽의 문자 범위 또는 text가 파싱 본문과 다릅니다.")
        else:
            found, cursor = [], page_start
            while cursor < page_end:
                index = ctx.text.find(entry.text, cursor, page_end)
                if index < 0:
                    break
                found.append(index)
                cursor = index + 1
            if not found:
                raise ValueError(f"PDF {entry.pdf_page}쪽에서 입력한 text를 찾지 못했습니다. 파싱 본문을 그대로 입력하세요.")
            if len(found) > 1 and entry.occurrence is None:
                raise ValueError(f"PDF {entry.pdf_page}쪽에서 text가 {len(found)}번 나옵니다. occurrence를 지정하세요.")
            choice = (entry.occurrence or 1) - 1
            if choice >= len(found):
                raise ValueError(f"PDF {entry.pdf_page}쪽의 occurrence가 일치 수를 넘습니다.")
            start, end = found[choice], found[choice] + len(entry.text)
        parent = next((span for span in spans if span.start <= start < end <= span.end), None)
        if parent is None:
            raise ValueError("입력 청크가 앞 단계의 분할 경계 또는 부모 범위를 넘습니다.")
        if len({scope(segment) for segment in segments_for_span(ctx.stream, start, end)}) > 1:
            raise ValueError("입력 청크가 서로 다른 섹션·모델·적용 조건을 섞습니다. 청크를 나누세요.")
        selected.append(replace(parent, start=start, end=end))
    selected = sorted(set(selected), key=lambda span: (span.start, span.end))
    if not p.keep_remaining:
        return selected
    remaining = []
    for span in spans:
        cursor = span.start
        for chosen in selected:
            if chosen.end <= cursor or chosen.start >= span.end:
                continue
            if chosen.start > cursor:
                remaining.append(replace(span, start=cursor, end=chosen.start))
            cursor = max(cursor, chosen.end)
        if cursor < span.end:
            remaining.append(replace(span, start=cursor))
    return sorted([*selected, *structured(remaining, p, ctx)], key=lambda span: (span.start, span.end))
