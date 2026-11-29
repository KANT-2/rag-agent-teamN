from types import SimpleNamespace

import pytest

from app.core.chunking.chunkers import approx_token_count
from app.operators import get
from app.operators.answer_ops import budget
from app.operators.capped_page_paragraphs import PageParagraphParams
from app.schemas.models import SearchResult, TableReference


def page(identifier, number, text):
    return SearchResult(chunk_id=identifier, document_id="doc", source_file="manual.pdf",
                        pdf_page=number, pdf_pages=[number], section_title="설정", text=text,
                        score=1 / number, rank=number, retrieval_method="expand_parent",
                        level="page", char_start=100, char_end=100+len(text), expanded_from=["child"])


def evaluate(text, anchor, cap=5, **options):
    first = page("front", 1, "front first paragraph has five words")
    parent = page("source", 2, text)
    start = parent.char_start + text.index(anchor)
    child = SimpleNamespace(document_id=parent.document_id, parent_id="source", source_file="manual.pdf",
                            pdf_pages=[2], text=anchor, char_start=start)
    ctx = SimpleNamespace(idx=SimpleNamespace(by_id={"child":child}))
    params = PageParagraphParams(page_tokens=cap, keep_first=1, max_tokens=options.pop("max_tokens", 100))
    parent = parent.model_copy(update=options)
    return parent, get("context","capped_page_paragraphs").fn([first,parent], params, ctx), budget([first,parent],params,ctx)


def test_source_aligned_paragraph_and_leading_full_page():
    text = "one two three four five\n\n암호를 입력합니다.\n\nseven eight nine ten eleven"
    parent, (records, _), _ = evaluate(text, "암호를 입력합니다.")
    front, excerpt = records
    assert front.chunk_id == "front" and front.token_count > 5
    assert excerpt.text == "암호를 입력합니다." and excerpt.citation_source_chunk_id == "source"
    assert excerpt.chunk_id != parent.chunk_id and excerpt.expanded_from == ["child"]
    assert text[excerpt.char_start - parent.char_start:excerpt.char_end - parent.char_start] == excerpt.text


def test_oversized_single_paragraph_fits_native_token_budget():
    text = "앞! 옆! 위! 아래! 왼쪽! 오른쪽! 끝!"
    parent, (records, _), _ = evaluate(text, "오른쪽!", cap=4, max_tokens=10)
    assert "오른쪽!" in records[1].text
    assert sum(approx_token_count(r.passage) for r in records) <= 10
    assert parent.text[records[1].char_start-100:records[1].char_end-100] == records[1].text
    _, (constrained, excluded), _ = evaluate(text, "오른쪽!", cap=4, max_tokens=6)
    assert len(constrained)==1 and excluded[0].reason.startswith("token_budget")


@pytest.mark.parametrize("changes", [{"char_start":99}, {"expanded_from":[]}, {"pdf_pages":[2,3]},
                                     {"table":TableReference(group_id="t",header="모델 | 속도")}])
def test_ambiguous_sources_and_structured_tables_keep_standard_budget(changes):
    _, candidate, baseline = evaluate("first part\n\nlonger text from the original source", "original", **changes)
    assert candidate == baseline
