import pytest

from app import operators
from app.config import ChunkingSpec
from app.core.chunking.chunkers import (
    _merge_pieces,
    _split_pieces,
    fixed_spans,
    recursive_unit_spans,
)
from app.core.chunking.stream import build_stream
from app.core.parsing.pymupdf_parser import parse_pdf
from app.pipeline.chunk_levels import build_levels

SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


def chunk(stream, *steps):
    spec = ChunkingSpec.model_validate({"levels": [{"name": "chunk", "steps": list(steps)}]})
    for step in spec.levels[0].steps:  # 기본값 채우기 (PipelineConfig 가 하는 것과 같게)
        step.params = operators.normalize_params("chunk", step.op, step.params)
    return build_levels(stream, spec)

TEXT = ("가나다라마바사. " * 30 + "\n\n" + "용지 걸림 해결 절차입니다.\n" * 20 + "\n\n" + "토너 교체 " * 50)


def covered(spans, n):
    return sorted({i for s, e in spans for i in range(s, e)}) == list(range(n))


@pytest.mark.parametrize("size,overlap", [(100, 0), (100, 30), (37, 5)])
def test_fixed_covers_text_and_overlap(size, overlap):
    spans = fixed_spans(0, len(TEXT), size, overlap)
    assert covered(spans, len(TEXT))                      # 원문 누락 없음
    assert all(e - s <= size for s, e in spans)
    for (_, e1), (s2, _) in zip(spans, spans[1:]):
        assert e1 - s2 == overlap                         # 겹침이 정확히 overlap 문자


def test_fixed_rejects_bad_overlap():
    with pytest.raises(ValueError):
        fixed_spans(0, 10, 5, 5)


def test_recursive_pieces_are_contiguous_and_bounded():
    pieces = _split_pieces(TEXT, 0, len(TEXT), SEPARATORS, 80)
    assert pieces[0][0] == 0 and pieces[-1][1] == len(TEXT)
    assert all(a[1] == b[0] for a, b in zip(pieces, pieces[1:]))   # 빈틈/중복 없음
    assert all(e - s <= 80 for s, e in pieces)


@pytest.mark.parametrize("overlap", [0, 40])
def test_recursive_covers_text(overlap):
    spans = recursive_unit_spans(TEXT, 0, len(TEXT), 150, overlap, SEPARATORS)
    assert covered(spans, len(TEXT))
    assert all(e - s <= 150 for s, e in spans)
    if overlap:
        overlaps = [e1 - s2 for (_, e1), (s2, _) in zip(spans, spans[1:])]
        assert all(0 <= o <= overlap for o in overlaps)
        assert any(o > 0 for o in overlaps)


def test_merge_terminates_when_overlap_large():
    pieces = [(i * 10, i * 10 + 10) for i in range(20)]
    spans = _merge_pieces(pieces, 30, 29)
    assert spans[-1][1] == 200 and len(spans) < 40


def test_section_chunks_respect_sections_and_model_blocks(lab_env):
    doc, pages = parse_pdf(lab_env / "data" / "pdfs" / "sample_manual.pdf")
    stream = build_stream(doc, pages)
    chunks = chunk(stream, {"op": "split_sections"}, {"op": "split_model_blocks"},
                   {"op": "recursive", "params": {"size": 500, "overlap": 0}})
    # 섹션 경계를 넘는 청크가 없다
    for c in chunks:
        assert len({tuple(s.section_path) for s in stream.segments if s.start < c.char_end and s.end > c.char_start}) == 1
    a = [c for c in chunks if "후면 커버" in c.text][0]
    b = [c for c in chunks if "드럼 장치" in c.text][0]
    assert a.applicable_models == ["MFC-A100DW"] and a.model_scope_basis == "explicit"
    assert b.applicable_models == ["MFC-B200DW"] and b.model_scope_basis == "explicit"
    assert "드럼" not in a.text
    # 명시 없는 섹션은 문서 전체 모델로 '가정' 하고 그 사실을 기록
    toner = [c for c in chunks if "토너" in c.text][0]
    assert toner.model_scope_basis == "document_default"
    assert set(toner.applicable_models) == {"MFC-A100DW", "MFC-B200DW"}


def test_chunk_ids_change_with_config(lab_env):
    doc, pages = parse_pdf(lab_env / "data" / "pdfs" / "sample_manual.pdf")
    s = build_stream(doc, pages)
    a = chunk(s, {"op": "fixed", "params": {"size": 100, "overlap": 0}})
    b = chunk(s, {"op": "fixed", "params": {"size": 120, "overlap": 0}})
    assert not {c.chunk_id for c in a} & {c.chunk_id for c in b}
