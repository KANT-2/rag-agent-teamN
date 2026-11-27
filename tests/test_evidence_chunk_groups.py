from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.config import ChunkingSpec
from app.core.chunking.stream import build_stream
from app.operators.chunk_ops import ChunkContext, Span
from app.operators.evidence_chunk_ops import (
    EvidenceParentParams, GroupEvidenceParams, expand_evidence_groups, group_evidence,
)
from app.pipeline.chunk_levels import build_levels
from app.pipeline.index_store import LoadedIndex
from app.pipeline.online import to_result
from app.schemas.models import Chunk, ContentBlock, Document, DocumentPage, TableReference


def source(blocks):
    doc = Document(document_id="manual", source_file="manual.pdf", title="Manual", page_count=1,
                   sha256="v1", document_models=["A", "B"])
    page = DocumentPage(document_id="manual", source_file="manual.pdf", pdf_page=1, printed_page="1",
                        text="", raw_text="", blocks=blocks, section_path=["설정"])
    return build_stream(doc, [page], skip_front_matter=False, scope_markers=lambda _: [])


def block(text, models=None, **kwargs):
    return ContentBlock(text=text, applicable_models=models, **kwargs)


def grouped(stream, **params):
    spans = [Span(s.start, s.end) for s in stream.segments]
    return group_evidence(spans, GroupEvidenceParams(**params), ChunkContext(stream))


def test_only_literal_model_titles_bridge_scopes():
    stream = source([block("기본 준비 단계"), block("A\n모델 A 절차입니다.", ["A"]),
                     block("B가 지원하는 기능입니다.", ["B"]), block("다른 조건", ["B"], conditions=["무선"])])
    groups = grouped(stream)
    assert [(x.start, x.end) for x in groups] == [
        (stream.segments[0].start, stream.segments[1].end),
        (stream.segments[2].start, stream.segments[2].end),
        (stream.segments[3].start, stream.segments[3].end),
    ]
    assert len(grouped(stream, labeled_models=False)) == 4
    assert len(grouped(stream, max_chars=5)) == 4


def test_table_is_a_complete_child_inside_its_explanation():
    stream = source([block("다음 용지 규격을 확인합니다."),
                     block("용지 종류: 일반 용지\n허용 무게: 100gsm", kind="table_row", group_id="limits"),
                     block("특수 용지는 수동 급지대를 사용합니다.")])
    steps = [{"op": "preserve_tables"}, {"op": "structured", "params": {"size": 100}}]
    spec = ChunkingSpec(levels=[{"name": "group", "steps": [*steps, {"op": "group_evidence"}]},
                               {"name": "window", "within": "group", "steps": steps}])
    chunks = build_levels(stream, spec)
    parents = [u for u in chunks if u.level == "group"]
    assert len(parents) == 1 and parents[0].text == stream.text.strip()
    table, = [u for u in chunks if u.level == "window" and u.table]
    assert table.parent_id == parents[0].chunk_id and table.table.group_id == "limits"
    assert table.passage in parents[0].text

    sized = spec.model_dump()
    sized["levels"][0]["steps"].append({"op": "fixed", "params": {"size": 8, "overlap": 0}})
    rebuilt = build_levels(stream, ChunkingSpec.model_validate(sized))
    assert [u.text for u in rebuilt if u.level == "group"] == [stream.text.strip()]


def test_external_headers_different_tables_and_unselected_content_stay_separate():
    stream = source([block("처음 설명"), block("원본 행 첫 번째"), block("원본 행 두 번째"), block("마지막 설명")])
    spans = [Span(s.start, s.end) for s in stream.segments]
    a, b, c, d = spans
    a_table = Span(b.start, b.end, table=TableReference(group_id="a", header="제품 | 규격"))
    b_table = Span(c.start, c.end, table=TableReference(group_id="b"))
    groups = group_evidence([a, a_table, b_table, d], GroupEvidenceParams(), ChunkContext(stream))
    assert groups[0] == a and groups[1] == a_table
    assert [(g.start, g.end) for g in groups[2:]] == [(c.start, d.end)]
    assert group_evidence([a, d], GroupEvidenceParams(), ChunkContext(stream)) == [a, d]


def ranked():
    def unit(key, start, end, level, parent=None):
        return Chunk(chunk_id=key, document_id="doc", source_file="manual.pdf", pdf_pages=[1], printed_pages=["1"],
                     section_title="설정", text="가" * (end - start), char_start=start, char_end=end,
                     level=level, parent_id=parent, chunk_index=0, method=level, token_count=end - start)
    groups = [unit("a", 0, 20, "group"), unit("b", 20, 32, "group"), unit("c", 32, 44, "group")]
    windows = [unit("w1", 0, 10, "window", "a"), unit("w2", 10, 20, "window", "a"),
               unit("w3", 20, 32, "window", "b"), unit("w4", 32, 44, "window", "c")]
    children = [unit("q" + str(i), w.char_start, w.char_end, "core", w.chunk_id) for i, w in enumerate(windows, 1)]
    units = groups + windows + children
    ix = LoadedIndex("ix", units, {u.chunk_id: u for u in units}, {}, {"group": None, "window": "group", "core": "window"}, {}, [])
    ctx = SimpleNamespace(idx=ix, note={}, result=lambda key, score, rank, method, details, **kw:
                          to_result(ix.by_id[key], score, rank, method, details=details, **kw))
    hits = [to_result(u, 1, i, "rerank", details={"first_stage_score": 0.5 if i < 4 else 0.25})
            for i, u in enumerate(children, 1)]
    return ctx, hits


def test_consolidates_siblings_and_refills_quota_from_remaining_ranks():
    ctx, hits = ranked()
    p = EvidenceParentParams(top_k=4, first_stage_floor=0.5, min_results=2, max_extra_chars=10)
    result = expand_evidence_groups(hits, p, ctx)
    assert [r.chunk_id for r in result] == ["a", "w3", "w4"]
    assert result[0].expanded_from == ["q1", "q2"] and [r.rank for r in result] == [1, 2, 3]
    assert ctx.note["evidence_groups"] == {"expanded": 1, "extra_chars": 10, "candidate_count": 4, "target_count": 3}
    assert [r.chunk_id for r in expand_evidence_groups(hits[:3], p, ctx)] == ["w1", "w2", "w3"]
    assert [r.chunk_id for r in expand_evidence_groups(hits, p.model_copy(update={"max_extra_chars": 9}), ctx)] == ["w1", "w2", "w3"]


def test_invalid_quota_or_ancestry_is_rejected():
    with pytest.raises(ValidationError):
        EvidenceParentParams(first_stage_floor=0.5)
    ctx, hits = ranked()
    with pytest.raises(ValueError, match="계층"):
        expand_evidence_groups(hits, EvidenceParentParams(group_level="wrong"), ctx)


def test_independent_groups_keep_a_compact_overlap_across_a_boundary():
    ctx, hits = ranked()
    ctx.idx.levels["window"] = None
    ctx.idx.by_id["w2"].char_end = 22
    ctx.idx.by_id["w2"].text += "가가"
    p = EvidenceParentParams(top_k=3, max_groups=1, max_extra_chars=20)
    assert [h.chunk_id for h in expand_evidence_groups(hits, p, ctx)] == ["w1", "w2", "w3"]
    ctx.idx.by_id["w2"].char_end = 20
    ctx.idx.by_id["w2"].text = "가" * 10
    assert [h.chunk_id for h in expand_evidence_groups(hits, p, ctx)] == ["a", "w3", "w4"]


def test_duplicate_children_keep_their_provenance_in_the_group():
    ctx, hits = ranked()
    other = ctx.idx.by_id["q1"].model_copy(update={"chunk_id": "q1b"})
    ctx.idx.by_id[other.chunk_id] = other
    extra = hits[0].model_copy(update={"chunk_id": other.chunk_id})
    result = expand_evidence_groups([hits[0], extra, *hits[1:]], EvidenceParentParams(top_k=3), ctx)
    assert [r.chunk_id for r in result] == ["a", "w3", "w4"]
    assert result[0].expanded_from == ["q1", "q1b", "q2"]
    bounded = EvidenceParentParams(top_k=4, first_stage_floor=0.5, min_results=2, max_groups=0)
    assert len(expand_evidence_groups([*hits, extra], bounded, ctx)) == 3


def test_covering_interval_is_specific_to_the_document_and_pdf_page():
    ctx, _ = ranked()
    child = ctx.idx.by_id["q1"]
    assert ctx.idx.covering_unit(child, "group").chunk_id == "a"
    for changed in ({"document_id": "other"}, {"pdf_pages": [2]}, {"pdf_pages": [1, 2]}):
        assert ctx.idx.covering_unit(child.model_copy(update=changed), "group") is None
