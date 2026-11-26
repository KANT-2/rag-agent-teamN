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


@pytest.mark.parametrize("answer", [
    "한 장에 최대 **16페이지(16 in 1)**를 인쇄하고 최대 **4페이지**를 복사합니다. [C1]",
    "일반 인쇄 속도는 분당 최대 28페이지입니다. [C1]",
    "두 면에 4쪽씩 인쇄합니다. [C1]",
])
def test_capacity_and_speed_do_not_claim_a_document_page(answer, paper_context):
    report = checked(answer, paper_context)
    assert report.status == "valid" and report.pages_match is None


def test_counts_and_document_references_in_the_same_answer(paper_context):
    report = checked("한 장에 최대 16페이지입니다. 57쪽과 99쪽을 참고하세요. [C1]", paper_context)
    assert report.status == "page_mismatch" and "[99]" in report.notes[0]


def test_an_explicit_reference_after_a_quantity_word_keeps_its_page(paper_context):
    report = checked("상세 규격은 최대 123쪽의 표를 참고하세요. [C1]", paper_context)
    assert report.status == "page_mismatch" and "[123]" in report.notes[0]


def test_partial_reference_preserves_only_a_cited_answer(paper_context):
    answer = "인쇄에는 일반 용지를 사용합니다. [C1]\n[미제공 항목] 확인할 수 없는 속도"
    c, = paper_context
    labels = {"C1": c.chunk_id}
    assert validate(answer, labels, [c], allow_partial_items=True).status == "valid"
    assert validate(answer, labels, [c]).declared_insufficient
    for body in ("[근거 부족]", "[C1]", "추가 정보가 필요합니다.", ""):
        assert validate(body + "\n[미제공 항목] 속도", labels, [c], allow_partial_items=True).declared_insufficient
    bad = answer.replace("[C1]", "[C8]")
    assert validate(bad, labels, [c], allow_partial_items=True).status == "invalid_citation"


@pytest.mark.parametrize("body", [
    "복사 한도는 4매입니다. [C1]\n인쇄 한도는 제공된 발췌문에 명시되어 있지 않습니다.",
    "복사 한도는 4매입니다. [C1]\n인쇄 한도는 설명서에서 확인할 수 없습니다. [C1]",
])
def test_a_separate_source_limitation_does_not_discard_a_cited_partial_answer(paper_context, body):
    report = validate(body + "\n[미제공 항목] 인쇄 한도", {"C1": "paper-page"}, paper_context, allow_partial_items=True)
    assert report.status == "valid" and not report.declared_insufficient


@pytest.mark.parametrize("line", [
    "설명서에는 한도가 80매이며 정확한 속도가 나와 있지 않습니다.",
    "용지를 당기십시오. 속도는 설명서에 나와 있지 않습니다.",
])
def test_uncited_additional_claim_is_not_a_missing_field(paper_context, line):
    answer = "한도는 4매입니다. [C1]\n" + line + "\n[미제공 항목] 속도"
    assert validate(answer, {"C1":"paper-page"}, paper_context, allow_partial_items=True).declared_insufficient


def test_yield_and_file_page_counts_alongside_real_page_numbers(paper_context):
    report = checked("약 15,000페이지는 이 드럼의 평균 수명입니다. 작업당 1페이지이고 3페이지가 하나의 파일입니다. 57쪽을 참조하세요. [C1]", paper_context)
    assert report.pages_match is True
    assert "15000" in checked("15,000쪽의 표를 참조하세요. [C1]", paper_context).notes[0]
