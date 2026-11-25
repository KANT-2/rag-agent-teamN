"""A merged search chunk must not turn a second-page fact into a first-page citation."""
from types import SimpleNamespace

from app.core.generation.prompts import context_blocks, format_context
from app.core.validation.citations import render_sources, validate
from app.observability.provider_usage import ProviderUsage
from app.operators.post_ops import _span_result
from app.schemas.models import ContextRecord, SearchResult
from app.submission.runner import _response


def context(**changes):
    row = dict(chunk_id="merged", source_file="policy.pdf", pdf_pages=[1, 2],
               printed_pages=["i", "ii"], section_title="Deadline", applicable_models=[],
               text="Introduction.\n\nApplications close on 31 December.", token_count=12,
               char_start=0, char_end=51)
    return ContextRecord(**(row | changes))


def test_unsliced_merged_context_never_claims_its_first_page():
    report = validate("PDF 2쪽의 마감일은 12월 31일입니다. [C1]", {"C1": "merged"}, [context()])
    assert report.pages_match is True  # The number exists in the range, not proof of exact attribution.
    assert report.status == "ambiguous_page"
    assert report.citations[0].pdf_page is None
    assert report.citations[0].printed_page is None
    assert report.citations[0].pdf_pages == [1, 2]
    assert report.citations[0].printed_pages == ["i", "ii"]
    sources = render_sources(report)
    assert "PDF 1, 2쪽" in sources and "인용 쪽 미확정" in sources
    assert "PDF 1쪽 (" not in sources


def test_missing_page_metadata_does_not_crash_or_guess():
    report = validate("12월 31일입니다. [C1]", {"C1": "merged"}, [context(pdf_pages=[], printed_pages=[])])
    assert report.status == "ambiguous_page"
    assert report.citations[0].pdf_page is None
    assert "인용 쪽 미확정" in render_sources(report)


def test_ordinary_single_page_citation_serialization_stays_compatible():
    report = validate("12월 31일입니다. [C1]", {"C1": "merged"}, [context(pdf_pages=[2], printed_pages=["ii"])])
    assert report.status == "valid"
    assert report.citations[0].model_dump() == {
        "chunk_id": "merged", "source_file": "policy.pdf", "pdf_page": 2, "printed_page": "ii",
        "exists_in_context": True, "model_applicable": None, "notes": [],
    }
    assert render_sources(report) == "- policy.pdf · PDF 2쪽 (인쇄 페이지 ii) · merged"


def test_page_slice_labels_map_to_actual_physical_and_printed_pages():
    first = context(chunk_id="merged#pdf-1-0-14", pdf_pages=[1], printed_pages=["i"],
                    text="Introduction.", citation_source_chunk_id="merged")
    second = context(chunk_id="merged#pdf-2-14-51", pdf_pages=[2], printed_pages=["ii"],
                     text="Applications close on 31 December.", citation_source_chunk_id="merged")
    prompt, labels = format_context([first, second])
    assert "PDF page 1 · printed page i" in prompt
    assert "PDF page 2 · printed page ii" in prompt
    assert context_blocks(prompt) == [("C1", first.text), ("C2", second.text)]
    report = validate("마감일은 12월 31일입니다. [C2]", labels, [first, second])
    assert report.status == "valid"
    assert [(c.pdf_page, c.printed_page) for c in report.citations] == [(2, "ii")]


def test_legacy_single_page_prompt_has_no_new_source_line():
    ordinary = context(pdf_pages=[2], printed_pages=["ii"])
    prompt, labels = format_context([ordinary])
    assert labels == {"C1": "merged"}
    assert prompt == f"[C1] 섹션: Deadline\n적용 모델: 불명확\n내용:\n{ordinary.text}"
    assert "citation_source_chunk_id" not in ordinary.model_dump()


def test_runner_does_not_hide_one_ambiguous_citation_behind_another_resolved_one():
    merged = context(source_file="laser_dcpl2508dw.pdf")
    resolved = context(chunk_id="resolved", source_file="laser_dcpl2508dw.pdf", pdf_pages=[3], printed_pages=["iii"])
    answer = "서로 다른 두 근거입니다. [C1][C2]"
    report = validate(answer, {"C1": "merged", "C2": "resolved"}, [merged, resolved])
    out = {"generation": {"answer": answer}, "context": [merged.model_dump(), resolved.model_dump()],
           "validation": report.model_dump(), "retrieval": [{"chunk_id": "merged"}, {"chunk_id": "resolved"}]}
    response = _response(out, ProviderUsage(generation_calls=1, input_tokens=20, output_tokens=10),
                         "gpt-6-luna", "text-embedding-3-small")
    assert response["abstained"] is True and response["evidence"] == []


def test_clipped_expansion_offsets_exclude_unshown_source_tail():
    document = "  \nFirst page text.\n\nSecond page source.\n  "
    idx = SimpleNamespace(docs={"d": document}, span_text=lambda doc, start, end: document[start:end].strip())
    base = SearchResult(chunk_id="c", document_id="d", source_file="policy.pdf", pdf_page=1, pdf_pages=[1, 2],
                        printed_pages=["i", "ii"], section_title="s", text=document.strip(), score=1, rank=1,
                        retrieval_method="dense")
    result = _span_result(SimpleNamespace(idx=idx), base, "d", 0, len(document), [base], "expanded",
                          "expand_neighbors", ["c"], 20)
    assert result.char_start == 3
    assert result.char_end == 23
    assert result.text == document[3:23] + "…"
    assert result.details["source_text_truncated"] is True
