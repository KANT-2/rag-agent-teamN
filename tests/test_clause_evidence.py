from types import SimpleNamespace

from app.core.validation.citations import validate
from app.operators import get
from app.operators.clause_evidence_ops import (
    ClauseEvidenceParams,
    _novel_source,
    _pieces,
    _replacement,
    _windows,
    clause_evidence,
)
from app.operators.manual_evidence_ops import _source_record, _table_parts
from app.pipeline.online import to_result
from app.pipeline.page_boundaries import PageBoundary
from app.schemas.models import SearchQuery, TableReference
from tests.test_contiguous_evidence import source


def number_query(units, idx, placement="append", **options):
    text = "최대 인쇄 용량은 몇 매입니까?"
    ctx = SimpleNamespace(
        idx=idx,
        note={},
        query=SearchQuery(
            raw_question=text,
            normalized=text,
            detected_models=["A"],
            model_filter=["A"],
        ),
    )
    params = ClauseEvidenceParams(
        top_k=1, join_selected=False, clause_chars=100, placement=placement, **options
    )
    hits = [to_result(u, 1, n, "fixture") for n, u in enumerate(units, 1)]
    selected, excluded = clause_evidence(hits, params, ctx)
    return selected, excluded, ctx.note


def test_registered_operator_recovers_a_citable_source_from_a_lower_rank():
    assert get("context", "clause_evidence").fn is clause_evidence
    units, idx = source(
        [
            "제품의 전원을 켜고 액정 표시를 확인합니다.",
            "최대 인쇄 용량은 표준 용지를 기준으로 250매입니다.",
        ]
    )
    records, excluded, note = number_query(units, idx)
    last = records[-1]
    assert len(records) == 2 and last.citation_source_chunk_id == units[1].chunk_id
    assert note["clause_evidence"]["rank"] == 2 and not excluded
    assert last.text == idx.docs["doc"][last.char_start : last.char_end]
    report = validate("250매입니다. [C2]", {"C2": last.chunk_id}, records, ["A"])
    assert report.status == "valid" and report.citations[0].pdf_page == 8
    records, _, note = number_query(units, idx, placement="replace")
    assert len(records) == 1 and "clause_evidence" not in note


def test_rank_limit_skips_the_proposal_and_preserves_the_previous_default():
    units, idx = source(
        ["전원을 켜고 화면이 켜졌는지 확인합니다.", "최대 인쇄 용량은 250매입니다."]
    )
    records, excluded, note = number_query(units, idx, proposal_rank_limit=1)
    assert [r.chunk_id for r in records] == [units[0].chunk_id]
    assert [r.chunk_id for r in excluded] == [units[1].chunk_id]
    assert note["clause_skipped_rank"] == 2 and "clause_evidence" not in note
    assert "proposal_rank_limit" not in ClauseEvidenceParams().model_dump()


def test_table_header_counts_against_budget_and_rows_never_get_cut():
    text = "열 1: 보통지\n열 2: 150매\n\n열 1: 두꺼운 용지\n열 2: 100매"
    table = TableReference(group_id="paper", header="용지 종류 | 최대 매수")
    rows, _ = _table_parts(text, table.header)
    limit = max(len(table.passage(text[a:b])) for a, b in rows)
    windows, header = _windows(text, table, limit)
    assert [(a, b) for a, b, _ in windows] == rows
    assert all(len(header.passage(text[a:b])) <= limit for a, b, _ in windows)
    assert not _windows(text, table, 9)[0]


def test_model_header_travels_with_its_own_steps():
    text = (
        "DCP-T730DW\n\n1. 모델 전용 용지함을 열고 용지를 넣습니다.\n\n"
        "DCP-T830DW\n\n1. 다용도 급지 장치를 열고 용지를 넣습니다."
    )
    windows, _ = _windows(text, None, 65)
    for model in ("DCP-T730DW", "DCP-T830DW"):
        assert any(
            text[a:b].startswith(model)
            and list(models) == [model]
            and "넣습니다" in text[a:b]
            for a, b, models in windows
        )
    assert not any(
        "DCP-T730DW" in text[a:b] and "DCP-T830DW" in text[a:b] for a, b, _ in windows
    )


def test_misaligned_page_or_stream_cannot_supply_evidence():
    (u,), idx = source(["이 부분에는 최대 인쇄 용량이 들어 있습니다."])
    idx.page_boundaries["doc"] = (PageBoundary(6, 0, len(u.text)),)
    assert not list(_pieces(u, [], idx, 200))
    idx.page_boundaries["doc"] = (PageBoundary(8, 0, len(u.text)),)
    assert list(_pieces(u, [], idx, 200))
    idx.docs["doc"] = "x" + u.text[1:]
    assert not list(_pieces(u, [], idx, 200))


def test_duplicate_text_from_another_model_or_page_does_not_cover_its_peer():
    units, _ = source(["두 모델이 공유하는 설정은 이와 같습니다."] * 2)
    a, b = map(_source_record, units)
    assert not _novel_source(b, [a])
    assert _novel_source(b, [a.model_copy(update={"applicable_models": ["B"]})])
    assert _novel_source(b, [a.model_copy(update={"pdf_pages": [9]})])


def test_replacement_preserves_scope_unique_conditions_and_strongly_matched_clauses():
    units, idx = source(
        [
            "첫째 절차의 근거입니다.",
            "둘째 절차 역시 확인합니다.",
            "두 발췌에 반복된 전원 설정 설명입니다.",
            "추가 행의 근거입니다.",
        ]
    )
    head, second, tail, piece = map(_source_record, units)
    base = [head, second, tail]
    assert _replacement(base, [[0.5], [0.6], [0.2]], [0.4], piece, ["A"], idx) == 2
    assert _replacement(base, [[0.5], [0.6], [0.9]], [0.4], piece, ["A"], idx) is None
    idx.by_id[units[2].chunk_id] = units[2].model_copy(
        update={"conditions": ["양면 전용"]}
    )
    assert _replacement(base, [[0.5], [0.6], [0.2]], [0.4], piece, ["A"], idx) is None
