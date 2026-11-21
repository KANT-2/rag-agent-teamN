"""청킹 계층 엔진: 계층마다 청킹 연산자 목록을 차례로 적용하고, 부모·자식 계보를 잇는다.

- within 이 없는 계층은 문서 전체 구간 [0, len) 에서 시작한다.
- within 이 있는 계층(자식)은 부모 청크의 '고유 구간'에서 시작한다. 고유 구간 = 부모 i 의 시작 ~ 다음 부모 시작
  (부모끼리 겹쳐도 자식은 정확히 한 부모에만 속하고, 같은 원문이 두 번 색인되지 않는다).
- 자식의 parent_id, 부모의 child_ids 가 채워진다. 청크 ID 는 계층마다 다르다.
"""
from __future__ import annotations

from app.cancellation import checkpoint
from app.config import ChunkConfig, ChunkingSpec, stable_hash
from app.core.chunking.chunkers import legacy_tag, spans_to_units
from app.core.chunking.stream import DocStream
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


def build_levels(stream: DocStream, chunking: ChunkingSpec, legacy: ChunkConfig | None = None) -> list[Chunk]:
    """문서 하나 → 모든 계층의 청크 (계층 순서대로)."""
    from app import operators
    from app.operators.chunk_ops import ChunkContext, Span

    ctx = ChunkContext(stream)
    by_level: dict[str, list[Chunk]] = {}
    for lv in chunking.levels:
        if lv.within:
            spans = [Span(s, e, pid) for s, e, pid in parent_cores(by_level[lv.within])]
        else:
            spans = [Span(0, len(stream.text))]
        for st in lv.steps:
            checkpoint()
            op = operators.get("chunk", st.op)
            spans = op.fn(spans, op.parse(st.params), ctx)
        if legacy is not None and len(chunking.levels) == 1:
            tag, method = legacy_tag(legacy), legacy.method   # 예전 인덱스와 같은 청크 ID
        else:
            tag, method = level_tag(lv.name, lv.steps), "+".join(s.op for s in lv.steps)
        by_level[lv.name] = spans_to_units(stream, [(s.start, s.end, s.parent) for s in spans], tag, method, lv.name)
    units = [u for lv in chunking.levels for u in by_level[lv.name]]
    index = {u.chunk_id: u for u in units}
    for u in units:
        if u.parent_id and u.parent_id in index:
            index[u.parent_id].child_ids.append(u.chunk_id)
    return units


def level_stats(units: list[Chunk]) -> dict[str, dict]:
    from app.core.chunking.chunkers import chunk_stats

    out: dict[str, dict] = {}
    for name in dict.fromkeys(u.level for u in units):
        group = [u for u in units if u.level == name]
        out[name] = {**chunk_stats(group), "with_parent": sum(1 for u in group if u.parent_id),
                     "children_avg": round(sum(len(u.child_ids) for u in group) / len(group), 2) if group else 0}
    return out
