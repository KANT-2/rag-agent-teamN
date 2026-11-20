from app.config import ParseConfig
from app.core.parsing.models_detect import find_models, find_models_in_query, is_model_only_line, normalize_model
from app.core.parsing.pymupdf_parser import parse_pdf


def test_parse_sample(lab_env):
    doc, pages = parse_pdf(lab_env / "data" / "pdfs" / "sample_manual.pdf", ParseConfig())
    assert doc.document_models == ["MFC-A100DW", "MFC-B200DW"]
    p2 = pages[1]
    assert p2.pdf_page == 2 and p2.printed_page == "1"           # PDF 페이지 ≠ 인쇄 페이지
    assert p2.breadcrumb == ["Home", "문제 해결", "용지 걸림"]
    assert not p2.text.startswith("Home")                         # breadcrumb 분리
    assert not p2.text.rstrip().endswith("\n1")                   # 페이지 번호 꼬리 제거
    assert p2.section_path == ["문제 해결", "용지 걸림"]
    # breadcrumb 없는 연속 페이지도 TOC 로 섹션 유지
    assert pages[3].breadcrumb == [] and pages[3].section_title == "무선 LAN 설정"


def test_breadcrumb_kept_when_disabled(lab_env):
    _, pages = parse_pdf(lab_env / "data" / "pdfs" / "sample_manual.pdf", ParseConfig(strip_breadcrumb=False))
    assert pages[1].text.startswith("Home")


def test_model_detection():
    assert normalize_model("mfc l2880dw") == "MFC-L2880DW"
    assert find_models("(DCP-T830DW/MFC-T930DW) 출력") == ["DCP-T830DW", "MFC-T930DW"]
    assert is_model_only_line("DCP-T530DW/DCP-T535DW/")
    assert not is_model_only_line(">> DCP-T530DW 기타")
    assert find_models_in_query("mfcl2880dwxl 토너") == ["MFC-L2880DWXL"]
    assert find_models_in_query("T830DW 잉크", ["DCP-T830DW", "DCP-T835DW"]) == ["DCP-T830DW"]
