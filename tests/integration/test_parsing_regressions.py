"""실제 Brother PDF 파싱 회귀 (파싱 A/B/C/D 실험 2026-11-24 에서 원본 쪽과 대조해 확인한 사례).

    pytest -m integration tests/integration/test_parsing_regressions.py

PDF 가 없으면 건너뛴다 (scripts/download_pdfs.sh). 기대값은 원본 쪽 이미지를 보고 적었다.
"""
from pathlib import Path

import pytest

from app.config import PipelineConfig
from app.core.chunking.stream import build_stream
from app.core.parsing.models_detect import find_models
from app.operators import get
from app.operators.parse_ops import ParseContext

pytestmark = pytest.mark.integration
PDFS = Path(__file__).resolve().parents[2] / "data" / "pdfs"
DCP7 = find_models("DCP-T530DW/DCP-T535DW/DCP-T536DW/DCP-T730DW/DCP-T735DW/DCP-T830DW/DCP-T835DW")
MFC2 = ["MFC-T930DW", "MFC-T935DW"]
L_G1 = find_models("HL-L2464DW/DCP-L2605DW/DCP-L2640DW/MFC-L2800DW/MFC-L2805DW")
L_G2 = find_models("HL-L2480DW/DCP-L2680DW/MFC-L2820DW/MFC-L2885DW/MFC-L2880DW/MFC-L2880DWXL/MFC-L2920DW")

# (PDF, PDF 쪽, 그 쪽 본문 문구, 문구가 적용되는 모델) — PR #2: 두 줄로 넘어간 모델 소제목
WRAPPED_HEADERS = [
    ("inkjet_dcpt830dw.pdf", 405, "점검 시트 및 위치 조정 가이드가 인쇄됩니다", DCP7),
    ("inkjet_dcpt830dw.pdf", 405, "제품에서 검사 시트가 인쇄됩니다", MFC2),
    ("inkjet_dcpt830dw.pdf", 420, "[Time Zone (시간대)]", DCP7),
    ("inkjet_dcpt830dw.pdf", 420, "시간대를 입력한 다음", MFC2),
    ("laser_dcpl2508dw.pdf", 142, "[정렬]을 누릅니다", L_G2),
    ("laser_dcpl2508dw.pdf", 142, "[정렬]를 선택한 다음 OK를 누릅니다", L_G1),
    ("laser_dcpl2508dw.pdf", 41, "[양면 피드]을 누릅니다", L_G2),
]


def _segments(parser: str, pdf: str, page: int):
    path = PDFS / pdf
    if not path.exists():
        pytest.skip("PDF 없음 — scripts/download_pdfs.sh")
    op = get("parse", parser)
    # 쪽 경계의 모델 범위가 앞쪽 구간에 따라 달라지지 않도록 같은 섹션이 시작되는 앞쪽 몇 장을 함께 읽는다
    document, pages = op.fn(path, op.parse({}), ParseContext(pages=range(page - 4, page)))
    stream = build_stream(document, pages, PipelineConfig().chunking.skip_front_matter)
    return [(seg, stream.text[seg.start:seg.end]) for seg in stream.segments if seg.pdf_page == page]


def _squash(text: str) -> str:
    return "".join(text.split())


@pytest.mark.parametrize("parser", ["pymupdf", "layout"])
@pytest.mark.parametrize(("pdf", "page", "phrase", "models"), WRAPPED_HEADERS)
def test_wrapped_model_header_keeps_full_scope(parser, pdf, page, phrase, models):
    """두 줄 소제목 아래 절차가 두 줄의 모델 전체에 적용되고, 다른 모델 그룹이 섞이지 않는다."""
    found = [seg for seg, text in _segments(parser, pdf, page) if _squash(phrase) in _squash(text)]
    assert found, phrase
    assert sorted(found[0].models) == sorted(models)
    assert found[0].basis == "explicit"


@pytest.mark.parametrize("parser", ["pymupdf", "layout"])  # F2: 최신 main 에서 pymupdf 도 해결됨 (예전 strict xfail)
@pytest.mark.parametrize(("pdf", "page", "orphan"), [
    ("inkjet_dcpt830dw.pdf", 405, ["DCP-T835DW"]),
    ("laser_dcpl2508dw.pdf", 142, ["MFC-L2920DW"]),
])
def test_wrapped_navigation_line_is_not_a_model_header(parser, pdf, page, orphan):
    """'>> A/B/' + 'C' 로 줄바꿈된 안내줄에서 둘째 줄의 모델만 적용된 조각이 생기지 않는다."""
    assert not [seg for seg, _ in _segments(parser, pdf, page) if seg.basis == "explicit" and seg.models == orphan]


def test_layout_keeps_steps_next_to_figures():
    """F1 잉크젯 325쪽: 그림 영역을 표로 오인해 3·4단계 문장이 본문에서 사라지던 문제 (layout)."""
    path = PDFS / "inkjet_dcpt830dw.pdf"
    if not path.exists():
        pytest.skip("PDF 없음 — scripts/download_pdfs.sh")
    steps = ["제품 안쪽에 있는 두 개의 녹색 레버를 당겨", "걸린 용지 (1)을 제품 밖으로 서서히 꺼냅니다"]
    results = {}
    for parser in ("pymupdf", "layout"):
        op = get("parse", parser)
        _, pages = op.fn(path, op.parse({}), ParseContext(pages=range(324, 325)))
        results[parser] = [_squash(s) in _squash(pages[0].text) for s in steps]
    assert results["pymupdf"] == [True, True]
    assert results["layout"] == [True, True], f"layout 이 그림 옆 단계 문장을 잃음: {results['layout']}"


def test_layout_keeps_all_five_steps_in_order_on_figure_page():
    """F1 같은 쪽: 1~5단계 번호 문장이 모두 원래 순서로 남는다 (그림을 표로 쓰지 않음)."""
    path = PDFS / "inkjet_dcpt830dw.pdf"
    if not path.exists():
        pytest.skip("PDF 없음 — scripts/download_pdfs.sh")
    op = get("parse", "layout")
    _, pages = op.fn(path, op.parse({}), ParseContext(pages=range(324, 325)))
    text = _squash(pages[0].text)
    marks = [text.find(_squash(f"{n}. ")) for n in range(1, 6)]
    assert all(m >= 0 for m in marks) and marks == sorted(marks), marks
    assert not [t for t in pages[0].tables if sum(bool(str(c or "").strip()) for r in t.rows for c in r) <= 1]
