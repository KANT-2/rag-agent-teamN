from types import SimpleNamespace

import pytest

from app.core.validation.citations import validate
from app.operators.contiguous_evidence_ops import (
    ContiguousEvidenceParams,
    _joined,
    contiguous_evidence,
)
from app.operators.manual_evidence_ops import _source_record
from app.pipeline.index_store import LoadedIndex
from app.pipeline.online import to_result
from app.schemas.models import Chunk, SearchQuery, TableReference


def source(texts, gap="\n\n"):
    units, start = [], 0
    stream = gap.join(texts)
    for i, text in enumerate(texts):
        unit = Chunk(
            chunk_id=f"unit-{i}",
            document_id="doc",
            source_file="manual.pdf",
            pdf_pages=[8],
            printed_pages=["3"],
            section_title="용량",
            section_path=["사양", "용량"],
            parent_id="page",
            text=text,
            char_start=start,
            char_end=start + len(text),
            token_count=5,
            chunk_index=i,
            method="fixture",
            applicable_models=["A"],
            conditions=["단면"],
        )
        units.append(unit)
        start += len(text) + len(gap)
    parent = units[0].model_copy(
        update={
            "chunk_id": "page",
            "parent_id": None,
            "level": "page",
            "text": stream,
            "char_end": len(stream),
        }
    )
    records = [parent, *units]
    idx = LoadedIndex(
        "idx",
        records,
        {r.chunk_id: r for r in records},
        {},
        {"page": None, "chunk": "page"},
        {},
        ["A"],
        docs={"doc": stream},
    )
    return units, idx


def select(hits, idx, **params):
    question = "용량 제한은?"
    ctx = SimpleNamespace(
        idx=idx,
        query=SearchQuery(
            raw_question=question,
            normalized=question,
            model_filter=["A"],
            detected_models=["A"],
        ),
        note={},
    )
    records, excluded = contiguous_evidence(
        [to_result(c, 1, i, "fixture") for i, c in enumerate(hits, 1)],
        ContiguousEvidenceParams(**params),
        ctx,
    )
    return records, excluded, ctx.note["source_boundary_changes"]


def test_join_preserves_source_order_offsets_both_children_and_single_page_citation():
    chunks, idx = source(["용지함의 사양", "용량은 150매입니다."])
    records, excluded, changes = select(chunks[::-1], idx)
    (r,) = records
    assert (
        r.text
        == idx.docs["doc"][r.char_start : r.char_end]
        == "\n\n".join(c.text for c in chunks)
    )
    assert (
        r.expanded_from == [c.chunk_id for c in chunks]
        and r.citation_source_chunk_id == "page"
    )
    assert (
        r.vector_row is None
        and not excluded
        and changes[0]["kind"] == "joined_selected"
    )
    report = validate("150매입니다. [C1]", {"C1": r.chunk_id}, records, ["A"])
    assert report.status == "valid" and report.citations[0].pdf_page == 8


@pytest.mark.parametrize(
    "update",
    [
        {"parent_id": "other"},
        {"document_id": "other"},
        {"pdf_pages": [9]},
        {"section_path": ["다른 절"]},
        {"section_title": "다른 제목"},
        {"conditions": ["양면"]},
        {"applicable_models": ["B"]},
        {"model_scope_basis": "explicit"},
    ],
)
def test_differently_scoped_neighbors_are_not_joined(update):
    chunks, idx = source(["첫 번째", "두 번째"])
    changed = chunks[1].model_copy(update=update)
    assert (
        _joined(
            chunks[0], _source_record(chunks[0]), changed, _source_record(changed), idx
        )
        is None
    )


def test_does_not_skip_unreported_text_or_intervening_siblings():
    chunks, idx = source(["처음", "마지막"], gap=" 다른 조건 ")
    assert not select(chunks, idx)[2]
    chunks, idx = source(["시작", "중간", "종료"])
    assert not select([chunks[0], chunks[2]], idx)[2]
    wrong = _source_record(chunks[1]).model_copy(update={"text": "새로 넣은 정보"})
    assert _joined(chunks[0], _source_record(chunks[0]), chunks[1], wrong, idx) is None


def test_table_row_widening_and_source_headers_are_verified():
    table = "항목: 용량\n값: 250매\n\n항목: 길이\n값: 30cm"
    (a, b), idx = source(["사양", table])
    b = b.model_copy(update={"table": TableReference(group_id="capacity")})
    record = _source_record(b).model_copy(
        update={
            "text": "250",
            "char_start": b.char_start + table.index("250"),
            "char_end": b.char_start + table.index("250") + 3,
        }
    )
    result = _joined(a, _source_record(a), b, record, idx)
    assert result.text == "사양\n\n항목: 용량\n값: 250매"
    other = a.model_copy(update={"table": TableReference(group_id="different")})
    assert _joined(other, _source_record(other), b, record, idx) is None
    header = b.model_copy(
        update={"table": TableReference(group_id="capacity", header="종류 | 최대값")}
    )
    assert _joined(a, _source_record(a), header, record, idx) is None


def test_restoring_one_missing_source_respects_extra_budget():
    chunks, idx = source(
        ["용지함의 최대 용량", "용량 제한은 매체의 종류와 무게에 따라 달라집니다."]
    )
    records, _, changes = select(
        chunks[:1], idx, join_selected=False, restore_neighbor=True, boundary_chars=60
    )
    assert (
        len(records) == 1
        and changes[0]["kind"] == "restored_neighbor"
        and changes[0]["added_chars"] <= 60
    )
    assert chunks[1].text in records[0].text
    records, _, changes = select(
        chunks[:1], idx, join_selected=False, restore_neighbor=True, boundary_chars=3
    )
    assert not changes and records[0].text == chunks[0].text


def test_explicit_reference_preserves_target_citation_and_skips_another_model():
    chunks, idx = source(
        ["용량 오류 원인\n참조 · 용량 확인", "제품에서 용량 제한값을 확인합니다."]
    )
    target = chunks[1].model_copy(
        update={
            "section_title": "용량 확인",
            "section_path": ["절차", "용량 확인"],
            "pdf_pages": [9],
            "printed_pages": ["4"],
        }
    )
    query_units = [idx.by_id["page"], chunks[0], target]
    for models, expected in [(["A"], 2), (["B"], 1)]:
        variant = target.model_copy(update={"applicable_models": models})
        units = [*query_units[:2], variant]
        index = LoadedIndex(
            "idx",
            units,
            {c.chunk_id: c for c in units},
            {},
            idx.levels,
            {},
            ["A", "B"],
            docs=idx.docs,
        )
        records, _, changes = select(
            chunks[:1], index, restore_reference=True, join_selected=False
        )
        assert len(records) == expected
        if changes:
            assert changes[0]["kind"] == "procedure_reference"
            assert records[1].chunk_id == target.chunk_id and records[1].pdf_pages == [
                9
            ]
