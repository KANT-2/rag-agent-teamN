"""청킹 계층 엔진: 계층마다 청킹 연산자 목록을 차례로 적용하고, 부모·자식 계보를 잇는다.

- within 이 없는 계층은 문서 전체 구간 [0, len) 에서 시작한다.
- within 이 있는 계층(자식)은 부모 청크의 '고유 구간'에서 시작한다. 고유 구간 = 부모 i 의 시작 ~ 다음 부모 시작
  (부모끼리 겹쳐도 자식은 정확히 한 부모에만 속하고, 같은 원문이 두 번 색인되지 않는다).
- 자식의 parent_id, 부모의 child_ids 가 채워진다. 청크 ID 는 계층마다 다르다.
"""
from __future__ import annotations

from app import operators
from app.cancellation import checkpoint
from app.config import ChunkingSpec, stable_hash
from app.core.chunking.chunkers import chunk_stats, spans_to_units
from app.core.chunking.stream import DocStream
from app.operators.chunk_ops import ChunkContext, Span
from app.schemas.models import Chunk


def parent_cores(parents: list[Chunk]) -> list[tuple[int, int, str]]:
    ordered = sorted(parents, key=lambda c: (c.char_start, c.char_end))
    out = []
    for i, p in enumerate(ordered):
        end = min(p.char_end, ordered[i + 1].char_start) if i + 1 < len(ordered) else p.char_end
        if end > p.char_start:
            out.append((p.char_start, end, p.chunk_id))
    return out


def level_tag(name: str, steps: list) -> str:
    return f"{name[:3]}{stable_hash([name, [s.model_dump() for s in steps]], 6)}"


def build_levels(stream: DocStream, chunking: ChunkingSpec) -> list[Chunk]:
    """문서 하나 → 모든 계층의 청크 (계층 순서대로)."""
    ctx = ChunkContext(stream)
    by_level: dict[str, list[Chunk]] = {}
    for lv in chunking.levels:
        protected = []
        table_groups = []
        if lv.within:
            parents = by_level[lv.within]
            inherited = {c.chunk_id: c.table for c in parents if c.table}
            spans = []
            # A child may explicitly choose a different row budget for the same table.
            regroup = any(st.op == "preserve_tables" for st in lv.steps)
            for s, e, pid in parent_cores(parents):
                if pid in inherited and not regroup:
                    protected.append(Span(s, e, pid, inherited[pid]))
                else:
                    spans.append(Span(s, e, pid))
        else:
            spans = [Span(0, len(stream.text))]
        for st in lv.steps:
            if st.op in {"overlap_next", "group_evidence"} and protected:
                spans = sorted([*protected, *spans], key=lambda span: (span.start, span.end))
                protected = []
            if protected and not spans:
                break
            checkpoint()
            op = operators.get("chunk", st.op)
            next_spans = op.fn(spans, op.parse(st.params), ctx)
            spans = []
            for span in next_spans:
                if span.preserve_as_group:
                    table_groups.append(span)
                elif span.table is not None:
                    protected.append(span)
                else:
                    spans.append(span)
        if protected or table_groups:
            spans = sorted([*protected, *table_groups, *spans], key=lambda s: (s.start, s.end))
        tag, method = level_tag(lv.name, lv.steps), "+".join(s.op for s in lv.steps)
        by_level[lv.name] = spans_to_units(stream, [(s.start, s.end, s.parent) for s in spans], tag, method, lv.name,
                                          tables={(s.start, s.end, s.parent): s.table for s in protected})
    units = [u for lv in chunking.levels for u in by_level[lv.name]]
    index = {u.chunk_id: u for u in units}
    for u in units:
        if u.parent_id and u.parent_id in index:
            index[u.parent_id].child_ids.append(u.chunk_id)
    return units


def level_stats(units: list[Chunk]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for name in dict.fromkeys(u.level for u in units):
        group = [u for u in units if u.level == name]
        out[name] = {**chunk_stats(group), "with_parent": sum(1 for u in group if u.parent_id),
                     "children_avg": round(sum(len(u.child_ids) for u in group) / len(group), 2) if group else 0}
    return out
