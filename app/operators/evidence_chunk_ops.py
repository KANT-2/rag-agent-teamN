"""Group complete manual passages at indexing time and budget their use as evidence."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from pydantic import BaseModel, Field, model_validator

from app.core.chunking.stream import Segment, segment_scope, segments_for_span
from app.operators import operator
from app.operators.chunk_ops import ChunkContext, Span


class GroupEvidenceParams(BaseModel):
    max_chars: int = Field(900, ge=1, le=20000, title="묶음 최대 글자 수",
                           description="원래 조각 하나가 더 길면 그대로 보존합니다.")
    include_tables: bool = Field(True, title="표와 같은 범위의 설명·각주 함께 묶기")
    labeled_models: bool = Field(True, title="원문에 모델 제목이 있는 절차 함께 묶기")


@dataclass
class _Part:
    span: Span
    first: Segment
    last: Segment
    labeled: bool
    has_table: bool


def _model_heading(text: str, segment: Segment) -> bool:
    """Recognize the complete list of applicable models on its own source line."""
    if segment.basis != "explicit" or not segment.models:
        return False
    first = text[segment.start:segment.end].lstrip().partition("\n")[0]
    names = {name.strip().casefold() for name in first.split("/") if name.strip()}
    return names == {name.casefold() for name in segment.models}


def _can_join(left: _Part, right: _Part, p: GroupEvidenceParams, text: str) -> bool:
    a, b = left.span, right.span
    if (a.parent != b.parent or a.end > b.start or text[a.end:b.start].strip()
            or b.end - a.start > p.max_chars):
        return False
    prev, following = left.last, right.first
    if (prev.pdf_page != following.pdf_page or prev.section_path != following.section_path
            or prev.conditions != following.conditions):
        return False
    if left.has_table or right.has_table:
        if not p.include_tables or (left.has_table and right.has_table):
            return False
        table = a if a.table else b
        if table.table and table.table.needs_header(text[table.start:table.end]):
            return False
        return segment_scope(prev) == segment_scope(following)
    if segment_scope(prev) == segment_scope(following):
        return True
    return (p.labeled_models and left.labeled and right.labeled
            and following.basis == "explicit")


@operator("chunk", "group_evidence", "원문 절차와 적용 범위 묶기", GroupEvidenceParams,
          "같은 쪽·절·조건의 인접 조각을 묶습니다. 표는 행과 열 제목이 온전할 때 설명과 묶고, 모델 적용 범위가 바뀔 때는 원문 제목을 보존합니다.")
def group_evidence(spans: list[Span], p: GroupEvidenceParams, ctx: ChunkContext) -> list[Span]:
    result = []
    pending = None
    for span in sorted(spans, key=lambda s: (s.start, s.end)):
        segments = segments_for_span(ctx.stream, span.start, span.end)
        # An input span from an arbitrary preceding operator can already cross a boundary.
        # Keep it intact, without using it to extend an adjacent scope.
        cut_row = any(ctx.text[s.start:span.start].strip() or ctx.text[span.end:s.end].strip()
                      for s in segments if s.kind == "table_row")
        if cut_row or not segments or len({(s.pdf_page, segment_scope(s)) for s in segments}) != 1:
            if pending is not None:
                result.append(pending.span)
                pending = None
            result.append(span)
            continue
        first = segments[0]
        labeled = first.basis == "document_default" or (
            span.start == first.start and _model_heading(ctx.text, first))
        part = _Part(span, first, segments[-1], labeled, span.table is not None)
        if pending is not None and _can_join(pending, part, p, ctx.text):
            has_table = pending.has_table or part.has_table
            combined = Span(pending.span.start, span.end, span.parent, preserve_as_group=has_table)
            pending = _Part(combined, pending.first, part.last, pending.labeled, has_table)
        else:
            if pending is not None:
                result.append(pending.span)
            pending = part
    if pending is not None:
        result.append(pending.span)
    return result


class EvidenceParentParams(BaseModel):
    compact_level: str = Field("window", min_length=1, title="기본 근거 계층")
    group_level: str = Field("group", min_length=1, title="원문 묶음 계층")
    max_extra_chars: int = Field(300, ge=0, le=20000, title="질문당 추가 원문 글자 수")
    max_groups: int = Field(1, ge=0, le=50, title="질문당 확장할 묶음 수")

    top_k: int | None = Field(None, ge=1, le=500, title="다음 후보로 보충할 최종 근거 수",
                              description="지정하면 한 묶음에 포함된 여러 검색 결과를 한 번만 쓰고 다음 순위에서 보충합니다.")
    first_stage_floor: float | None = Field(None, title="전달 수를 정할 1차 검색 점수 하한")
    min_results: int = Field(7, ge=1, le=500, title="점수 하한을 쓸 때 최소 근거 수")

    @model_validator(mode="after")
    def distinct_levels(self):
        if self.compact_level == self.group_level:
            raise ValueError("기본 근거와 묶음의 계층은 달라야 합니다.")
        if self.first_stage_floor is not None and (self.top_k is None or self.min_results > self.top_k):
            raise ValueError("점수 하한을 쓰려면 최소 개수 이상의 최종 근거 수가 필요합니다.")
        return self


@operator("post", "expand_evidence_groups", "글자 예산 안에서 원문 묶음 펼치기", EvidenceParentParams,
          "순위와 글자 예산에 맞춰 같은 쪽의 원문 묶음을 펼칩니다. 선택한 근거의 기존 오버랩도 보존합니다.",
          result_level="mixed")
def expand_evidence_groups(hits, p: EvidenceParentParams, ctx):
    if p.compact_level not in ctx.idx.levels or p.group_level not in ctx.idx.levels:
        raise ValueError("인덱스에서 기본 근거와 묶음 계층을 모두 찾을 수 있어야 합니다.")
    hierarchical = p.group_level in ctx.idx.ancestors(p.compact_level)
    choices = []
    members = defaultdict(list)
    origins = defaultdict(list)
    for hit in hits:
        unit = ctx.idx.by_id.get(hit.chunk_id)
        compact = ctx.idx.ancestor(unit, p.compact_level) if unit else None
        key = compact.chunk_id if compact else hit.chunk_id
        if origins[key]:
            if hit.chunk_id not in origins[key]:
                origins[key].append(hit.chunk_id)
            continue
        origins[key].append(hit.chunk_id)
        group = None
        if compact:
            group = (ctx.idx.ancestor(compact, p.group_level) if hierarchical
                     else ctx.idx.covering_unit(unit, p.group_level))
        choices.append((hit, compact, group))
        if group:
            members[group.chunk_id].append(key)

    quota = min(len(choices), p.top_k or len(choices))
    if p.first_stage_floor is not None:
        passing = sum(hit.details.get("first_stage_score", hit.score) >= p.first_stage_floor
                      for hit, _, _ in choices)
        quota = min(quota, max(p.min_results, passing))
    shortlist = choices[:quota]
    counts = Counter(group.chunk_id for _, _, group in shortlist if group)
    # A compact overlap can extend past an independently built group. Keep every selected tail.
    protected = {group.chunk_id for _, compact, group in shortlist if group
                 and (compact.char_start < group.char_start or compact.char_end > group.char_end)}
    # Prefer one source covering several highly ranked passages. Stable sort keeps retrieval order on ties.
    prioritized = sorted(shortlist, key=lambda item: -counts[item[2].chunk_id] if item[2] else 0)
    selected = set()
    considered = set()
    remaining = p.max_extra_chars
    capacity = len(choices)
    for _, compact, group in prioritized:
        if len(selected) >= p.max_groups:
            break
        if group is None or group.chunk_id in considered or group.chunk_id in protected:
            continue
        considered.add(group.chunk_id)
        lost_slots = len(members[group.chunk_id]) - 1
        if capacity - lost_slots < quota:
            continue
        extra = len(group.passage) - len(compact.passage)
        if (0 < extra <= remaining and len(group.pdf_pages) == 1 and group.pdf_pages == compact.pdf_pages
                and group.char_start <= compact.char_start and compact.char_end <= group.char_end):
            selected.add(group.chunk_id)
            capacity -= lost_slots
            remaining -= extra

    result = []
    emitted = set()
    for hit, compact, group in choices:
        if len(result) == quota:
            break
        target = group if group and group.chunk_id in selected else compact
        if target is None:
            result.append(hit.model_copy(update={"rank": len(result) + 1}))
        elif target.chunk_id not in emitted:
            emitted.add(target.chunk_id)
            if target is group:
                represented = [cid for member in members[target.chunk_id] for cid in origins[member]]
            else:
                represented = origins[target.chunk_id]
            result.append(ctx.result(target.chunk_id, hit.score, len(result) + 1, "expand_evidence_groups",
                {"child": hit.chunk_id, "child_rank": hit.rank, "evidence_level": target.level},
                expanded_from=represented))
    ctx.note["evidence_groups"] = {"expanded": len(selected), "extra_chars": p.max_extra_chars - remaining,
                                   "candidate_count": len(hits), "target_count": quota}
    return result
