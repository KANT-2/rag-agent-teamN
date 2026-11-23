"""실제 Brother PDF 파싱 검증.  pytest -m integration tests/integration"""
from pathlib import Path

import pytest

from app.config import PipelineConfig
from app.core.chunking.stream import build_stream
from app.operators import get
from app.pipeline.chunk_levels import build_levels

pytestmark = pytest.mark.integration
PDFS = Path(__file__).resolve().parents[2] / "data" / "pdfs"


@pytest.fixture(scope="module")
def inkjet():
    p = PDFS / "inkjet_dcpt830dw.pdf"
    if not p.exists():
        pytest.skip("PDF 없음 — scripts/download_pdfs.sh")
    cfg = PipelineConfig()
    parse = get("parse", cfg.parse.op)
    return parse.fn(p, parse.parse(cfg.parse.params), None)


def test_page_counts_and_labels(inkjet):
    doc, pages = inkjet
    assert doc.page_count == 466 and len(doc.document_models) == 9
    assert pages[40].printed_page == "35"                       # PDF 41쪽 = 인쇄 35쪽
    assert pages[40].section_title == "용지함에 봉투용지 넣기"
    assert not pages[40].text.startswith("Home")


def test_citation_page_matches_pdf(inkjet):
    """청크가 가리키는 pdf_page 에 실제로 그 청크 본문이 있다."""
    doc, pages = inkjet
    cfg = PipelineConfig()
    chunks = build_levels(build_stream(doc, pages, cfg.chunking.skip_front_matter), cfg.chunking)
    assert chunks
    by_page = {p.pdf_page: p.text for p in pages}
    for c in chunks[::50]:
        first_line = c.text.split("\n")[0][:30]
        assert any(first_line in by_page[p] for p in c.pdf_pages), (c.chunk_id, first_line)
