from types import SimpleNamespace

from app.operators.manual_evidence_ops import ManualEvidenceParams, manual_evidence
from app.pipeline.index_store import LoadedIndex
from app.pipeline.online import to_result
from app.schemas.models import Chunk, TableReference


def chunk(key, page, title, text, *, model="A", table=False, source="manual.pdf"):
    return Chunk(
        chunk_id=key,
        document_id=source,
        source_file=source,
        pdf_pages=[page],
        printed_pages=[str(page)],
        section_title=title,
        section_path=[title],
        text=text,
        char_start=0,
        char_end=len(text),
        token_count=30,
        chunk_index=page,
        method="fixture",
        applicable_models=[model],
        table=TableReference(group_id=key) if table else None,
        content_types=["table_row" if table else "procedure"],
    )


def collect(chunks, hits, question, **params):
    idx = LoadedIndex(
        "idx",
        chunks,
        {c.chunk_id: c for c in chunks},
        {},
        {"chunk": None},
        {},
        ["A", "B"],
    )
    ctx = SimpleNamespace(
        idx=idx, query=SimpleNamespace(normalized=question, model_filter=["A"]), note={}
    )
    config = ManualEvidenceParams(**params)
    records, _ = manual_evidence(
        [to_result(x, 1.0, n, "fixture") for n, x in enumerate(hits, 1)], config, ctx
    )
    assert sum(len(x.passage) for x in records) <= config.max_chars
    return records, ctx.note


def test_command_and_option_share_a_complete_row_and_verbatim_caption():
    headings = "열 1: 명령\n열 2: 옵션\n열 3: 설명"
    rows = [
        f"열 1: {i}\n열 2: 일반 항목\n열 3: 기본 동작을 수행합니다."
        for i in range(10, 20)
    ]
    row = "열 1: 45\n열 2: 3 측정 결과 전송\n열 3: 측정 결과를 보냅니다."
    c = chunk("table", 2, "명령 목록", "\n\n".join([headings, *rows, row]), table=True)
    records, _ = collect(
        [c], [c], "측정 결과를 전송하는 옵션은?", page_chars=100, max_chars=100
    )
    (out,) = records
    assert row in out.text and headings in out.passage
    assert out.pdf_pages == [2] and c.text[out.char_start : out.char_end] == out.text
    assert out.citation_source_chunk_id == c.chunk_id


def test_same_document_model_and_one_link_even_if_target_is_already_ranked():
    source = chunk("error", 2, "오류표", "급지 불량\n참조 · 부품 청소", table=True)
    target = chunk("steps", 5, "부품 청소", "물을 적신 천을 사용합니다.\n참조 · 마무리")
    last = chunk("finish", 6, "마무리", "전원을 연결합니다.")
    other = chunk("other", 1, "부품 청소", "다른 설명서의 절차", source="other.pdf")
    rows, note = collect(
        [source, target, last, other],
        [source, target],
        "급지 불량의 부품을 청소하는 방법",
    )
    assert [r.pdf_pages for r in rows] == [[2], [5]]
    assert note["followed_references"] == [{"from": "error", "to": "steps"}]
    wrong = target.model_copy(update={"applicable_models": ["B"]})
    rows, _ = collect([source, wrong, other], [source], "부품 청소")
    assert len(rows) == 1


def test_ambiguous_titles_and_oversize_rows_are_not_emitted_as_new_evidence():
    source = chunk("error", 2, "오류표", "급지 불량\n참조 · 부품 청소")
    a = chunk("a", 5, "부품 청소", "첫 절차")
    b = chunk("b", 18, "부품 청소", "다른 절차")
    rows, note = collect([source, a, b], [source], "부품 청소")
    assert len(rows) == 1 and not note["followed_references"]
    long_row = chunk(
        "large", 1, "표", "항목: 항목명\n내용: " + "긴 문구" * 100, table=True
    )
    rows, _ = collect([long_row], [long_row], "긴 문구", max_chars=100, page_chars=100)
    assert not rows


def test_explicit_table_intro_requires_adjacent_text_with_the_same_scope():
    from app.operators.manual_evidence_ops import _table_after_intro

    intro = chunk("intro", 2, "기능 설정", "다음 표를 사용합니다.")
    table = chunk("first-row", 2, "기능 설정", "열 1: 8\n열 2: 기능 선택", table=True)
    table = table.model_copy(
        update={
            "char_start": intro.char_end + 1,
            "char_end": intro.char_end + 1 + len(table.text),
        }
    )

    def index(target, gap):
        units = [intro, target]
        return LoadedIndex(
            "idx",
            units,
            {x.chunk_id: x for x in units},
            {},
            {"chunk": None},
            {},
            ["A"],
            docs={intro.document_id: intro.text + gap + table.text},
        )

    hit = to_result(intro, 1.0, 1, "fixture")
    assert _table_after_intro(hit, index(table, "\n")) == table
    assert _table_after_intro(hit, index(table, "X")) is None
    assert (
        _table_after_intro(
            hit, index(table.model_copy(update={"applicable_models": ["B"]}), "\n")
        )
        is None
    )
    assert (
        _table_after_intro(
            hit, index(table.model_copy(update={"pdf_pages": [3]}), "\n")
        )
        is None
    )


def test_conditional_context_keeps_prefix_and_bounds_only_new_evidence():
    from app.operators.conditional_evidence_ops import (
        ConditionalEvidenceParams,
        conditional_evidence,
    )
    from app.schemas.models import SearchQuery

    first = chunk("a", 1, "알파 장치", "알파 장치는 유선으로 연결합니다.")
    repeated = chunk("a2", 1, "알파 장치", first.text)
    other = chunk("b", 3, "베타 장치 크기", "베타 장치의 폭은 40 mm입니다.", model="B")
    unrelated = other.model_copy(update={"chunk_id": "x", "applicable_models": ["X"]})
    units = [first, repeated, unrelated, other]
    idx = LoadedIndex("idx", units, {c.chunk_id: c for c in units}, {}, {"chunk": None}, {}, ["A", "B"])
    hits = [to_result(c, 1, n, "fixture") for n, c in enumerate(units, 1)]
    params = ConditionalEvidenceParams(top_k=1, extra_passages=1, extra_chars=100, selection="complement")
    for q, models, expected in [
        ("연결 방식은?", ["A"], ["a"]),
        ("연결 방식과 폭을 각각 알려 주세요.", ["A", "B"], ["a", "b"]),
    ]:
        ctx = SimpleNamespace(idx=idx, query=SearchQuery(raw_question=q, normalized=q,
                              detected_models=models, model_filter=models), note={})
        base, _ = manual_evidence(hits, params, ctx)
        records, excluded = conditional_evidence(hits, params, ctx)
        assert records[:len(base)] == base
        assert [r.chunk_id for r in records] == expected
        assert sum(len(r.passage) for r in records[len(base):]) <= params.extra_chars
        assert not {e.chunk_id for e in excluded}.intersection(expected)


def test_conditional_context_can_follow_a_procedure_outside_the_ranked_results():
    from app.operators.conditional_evidence_ops import (
        ConditionalEvidenceParams,
        conditional_evidence,
    )
    from app.schemas.models import SearchQuery

    a = chunk("a", 1, "경고 원인", "경고의 원인은 먼지입니다.\n참조 · 센서 청소", table=True)
    b = chunk("b", 5, "센서 청소", "부드러운 천으로 센서를 닦습니다.")
    idx = LoadedIndex("idx", [a, b], {"a": a, "b": b}, {}, {"chunk": None}, {}, ["A"])
    q = "경고 원인은 무엇이고 센서 청소는 어떻게 하나요?"
    ctx = SimpleNamespace(idx=idx, query=SearchQuery(raw_question=q, normalized=q, detected_models=["A"],
                                                     model_filter=["A"]), note={})
    records, _ = conditional_evidence([to_result(a, 1, 1, "fixture")],
                                      ConditionalEvidenceParams(top_k=1, extra_passages=1, selection="complement"), ctx)
    assert [r.chunk_id for r in records] == ["a", "b"]
    assert ctx.note["additional_passages"] == [
        {"chunk_id": "b", "from": "a", "source": "procedure_reference", "rank": 1}]
