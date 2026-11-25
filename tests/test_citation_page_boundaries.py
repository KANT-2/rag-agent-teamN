"""A correct BP60MA answer must not be rejected as a reference to page 60."""
import pytest

from app.core.validation.citations import validate
from app.schemas.models import ContextRecord


@pytest.fixture
def paper_context():
    return [ContextRecord(chunk_id="paper-page", source_file="manual.pdf", pdf_pages=[57],
                          printed_pages=["51"], section_title="Recommended paper",
                          applicable_models=["DCP-T835DW"], text="A4 matte inkjet paper: BP60MA", token_count=12)]


def checked(answer, context):
    return validate(answer, {"C1": "paper-page"}, context, ["DCP-T835DW"])


def test_correct_product_code_and_citation_are_not_a_page_mismatch(paper_context):
    report = checked("DCP-T835DW의 A4 무광 잉크젯 용지는 **BP60MA**입니다. [C1]", paper_context)
    assert report.status == "valid"
    assert report.pages_match is None
    assert report.all_citations_exist and report.all_models_applicable


@pytest.mark.parametrize("identifier", ["BP60PA", "BP60MA에서", "MFC-P123", "P123-XL", "part_P123",
                                          "DCP-T830쪽", "BP60페이지", "제품P123", "P123A"])
def test_product_and_model_identifier_parts_are_not_page_references(identifier, paper_context):
    report = checked(f"제품 표기는 {identifier}입니다. [C1]", paper_context)
    assert report.status == "valid" and report.pages_match is None


@pytest.mark.parametrize("reference", ["p.57", "P57", "p. 51", "페이지 57", "51페이지", "57쪽",
                                         "p.57에서", "57페이지의", "51쪽을", "제51쪽"])
def test_real_pdf_and_printed_page_references_still_validate(reference, paper_context):
    report = checked(f"관련 설명은 {reference} 참고. [C1]", paper_context)
    assert report.status == "valid" and report.pages_match is True


@pytest.mark.parametrize("reference", ["p.123", "P123", "123페이지", "123쪽", "p.123에서", "123쪽의"])
def test_genuine_mismatched_page_references_are_still_rejected(reference, paper_context):
    report = checked(f"BP60MA의 설명은 {reference} 참고. [C1]", paper_context)
    assert report.status == "page_mismatch" and report.pages_match is False
    assert any("123" in note for note in report.notes)


def test_product_code_does_not_hide_a_real_page_mismatch(paper_context):
    report = checked("BP60MA는 p.57과 99쪽을 참고하세요. [C1]", paper_context)
    assert report.status == "page_mismatch"
    assert "[99]" in report.notes[0]
    assert "60" not in report.notes[0]
