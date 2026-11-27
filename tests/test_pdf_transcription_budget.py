from types import SimpleNamespace

from app.operators.excerpt_context_ops import ExcerptParams, PassageParams, format_compact_evidence, query_passages, ranked_excerpts
from app.operators.section_context_ops import section_blocks
from app.schemas.models import SearchResult
from scripts.repair_pdf_transcription import recover_inline


def test_repair_uses_font_and_source_wrap_without_changing_printable_codes():
    def line(*spans):
        return {"spans": [{"font": font, "text": text} for font, text in spans]}

    blocks = [{"lines": [
        line(("Arial", "3. "), ("BSymbolFont", "d"), ("Gulim", "을 눌러 수신합니다.")),
        line(("Arial", "예: brother/")), line(("Arial", "abc).")),
        line(("Arial", "버튼 a를 누름")),
        line(("Gulim", "버튼 "), ("BSymbolFont", "a"), ("Gulim", "를 누름")),
    ]}]
    text = "3. d을 눌러 수신합니다.\n**메뉴** `*51`\n예: brother/ abc).\nA / B\n버튼 a를 누름\n크기 * : 410, ** : 319, *** : 399"
    cleaned, counts = recover_inline(text, blocks, {"BSymbolFont"})
    assert "3. ◀을 눌러" in cleaned and "메뉴 *51" in cleaned
    assert "brother/abc" in cleaned and "A / B" in cleaned
    assert "버튼 a를 누름" in cleaned and "** : 319, *** : 399" in cleaned
    assert counts["glyphs"] == counts["wrapped_identifiers"] == 1
    assert "3. d을 눌러" in recover_inline(text, blocks, set())[0]


def test_literal_command_asterisks_survive_emphasis_around_a_code():
    text = "**`**RESET**`**  **메뉴**"
    cleaned, counts = recover_inline(text, [], set())
    assert cleaned == "**RESET**  메뉴"
    assert (counts["bold"], counts["inline_code"]) == (2, 1)


def test_section_keeps_the_whole_procedure_and_excludes_its_navigation_links():
    procedure = "1. 덮개를 엽니다.\n\n2. 롤러의 양쪽을 닦습니다.\n\n3. 마른 천으로 물기를 제거하고 덮개를 닫습니다."
    links = "\n\n관련 내용:\n\n- 상위 메뉴\n\n## 같은 페이지의 PDF 원문\n\n• 개요"
    h = _hit("p8", 8, procedure + links, 345)
    child = SimpleNamespace(text=procedure, char_start=345, char_end=345+len(procedure))
    ctx = SimpleNamespace(idx=SimpleNamespace(by_id={"child-p8":child}),
                          query=SimpleNamespace(normalized="급지 롤러 청소 후 완료 방법"))
    records, _ = section_blocks([h], ExcerptParams(max_chars=150, page_chars=100), ctx)
    assert len(records) == 1
    record = records[0]
    assert record.text == procedure
    assert (record.char_start, record.char_end) == (345, 345 + len(procedure))
    assert record.citation_source_chunk_id == h.chunk_id


def test_section_can_keep_a_match_in_the_appended_native_text():
    first = "그림 목록\n\n관련 내용:\n\n- 진단"
    native = "설정 값 127은 표의 마지막 행에만 나옵니다."
    text = first + "\n\n## 같은 페이지의 PDF 원문\n\n" + native
    h = _hit("p9", 9, text, 600)
    start = 600 + text.index(native)
    ctx = SimpleNamespace(idx=SimpleNamespace(by_id={"child-p9": SimpleNamespace(
        text=native, char_start=start, char_end=start+len(native))}),
        query=SimpleNamespace(normalized="표의 마지막 설정 값"))
    records, _ = section_blocks([h], ExcerptParams(max_chars=200, page_chars=100), ctx)
    assert [(r.text, r.char_start, r.char_end) for r in records] == [(native, start, start+len(native))]


def _hit(identifier, page, text, offset):
    return SearchResult(chunk_id=identifier, document_id="manual", source_file="test.pdf", pdf_page=page,
        pdf_pages=[page], printed_pages=[str(page-1)], section_title="시험", applicable_models=["A100", "B200"],
        model_scope_basis="document_default", text=text, score=1, rank=page, retrieval_method="parent",
        char_start=offset, char_end=offset+len(text), expanded_from=["child-"+identifier])


def test_excerpt_caps_preserve_physical_offsets_and_model_scopes():
    intro = "기본 안내 사항입니다. " * 25
    target = "급지 롤러는 젖은 천으로 닦고 마른 천으로 습기를 제거합니다."
    text = intro + "\n" + target + "\n" + intro
    h = _hit("p8", 8, text, 1000)
    other = _hit("p9", 9, "청소 예외 및 순서 안내. " * 12, 2000)
    child = SimpleNamespace(text=target, char_start=1000+text.index(target), char_end=1000+text.index(target)+len(target))
    ctx = SimpleNamespace(idx=SimpleNamespace(by_id={"child-p8":child}),query=SimpleNamespace(normalized="급지 롤러 청소"))
    for op, params in [(ranked_excerpts, ExcerptParams(top_k=3,max_chars=260,page_chars=160)),
                       (query_passages, PassageParams(top_k=3,max_chars=260,passage_chars=160))]:
        records, _ = op([h,other],params,ctx)
        assert any("급지 롤러" in r.text for r in records)
        assert sum(len(r.text) for r in records) <= 260
        for r in records:
            source = h if r.pdf_pages == [8] else other
            assert r.text == source.text[r.char_start-source.char_start:r.char_end-source.char_start]
        records[0].model_scope_basis = "explicit"
        msg, labels = format_compact_evidence(records)
        assert labels == {f"C{i}":r.chunk_id for i,r in enumerate(records,1)}
        assert msg.count("A100/B200") == 1
