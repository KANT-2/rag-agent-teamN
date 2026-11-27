from base64 import b64decode

import pymupdf

from app.core.parsing.models_detect import (
    find_models,
    find_models_in_query,
    is_model_only_line,
    normalize_model,
)
from app.core.parsing.pymupdf_parser import parse_pdf
from app.pipeline.offline import build_index
from app.storage import db
from app.storage.artifacts import read_jsonl
from app.storage.models import Artifact
from sqlalchemy import select


def _parsed_paths() -> list[str]:
    return [row["path"] for row in db.rows(select(Artifact.path).where(Artifact.category == "parsed")
                                           .order_by(Artifact.updated_at.desc(), Artifact.path))]


def test_parse_sample(lab_env):
    doc, pages = parse_pdf(lab_env / "data" / "pdfs" / "sample_manual.pdf")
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
    _, pages = parse_pdf(lab_env / "data" / "pdfs" / "sample_manual.pdf", strip_breadcrumb=False)
    assert pages[1].text.startswith("Home")


def test_parsed_artifact_retains_internal_link_and_image(lab_env, test_cfg):
    path = lab_env / "data" / "pdfs" / "linked_manual.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.new_page().insert_text((72, 72), "Troubleshooting")
        doc.set_page_labels([{"startpage": 1, "prefix": "A", "style": "D"}])
        page = doc[0]
        page.insert_text((72, 72), "Go to troubleshooting")
        link_rect = page.search_for("Go to troubleshooting")[0]
        page.insert_link({"kind": pymupdf.LINK_GOTO, "from": link_rect, "page": 1, "to": pymupdf.Point(72, 72)})
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, 2, 2, bytes([255, 0, 0] * 4), False)
        page.insert_image(pymupdf.Rect(72, 100, 92, 120), pixmap=pixmap)
        for x in (72, 140, 350):
            page.draw_line((x, 150), (x, 205))
        for y in (150, 175, 205):
            page.draw_line((72, y), (350, y))
        page.insert_text((80, 166), "Symbol")
        page.insert_text((150, 166), "Meaning")
        page.insert_text((150, 194), "Electrical hazard")
        triangle = page.new_shape()
        triangle.draw_polyline([(84, 196), (94, 181), (104, 196)])
        triangle.finish(color=None, fill=(0, 0, 0), closePath=True)
        triangle.commit()
        doc.save(path)

    test_cfg.chunking.skip_front_matter = False
    build_index(test_cfg, pdfs=[path])
    rows = read_jsonl(_parsed_paths()[0])
    page = rows[0]
    assert page["links"][0]["text"] == "Go to troubleshooting"
    assert page["links"][0]["target_page"] == rows[1]["pdf_page"] == 2
    assert page["links"][0]["target_printed_page"] == "A1"
    assert page["links"][0]["target_point"] == [72, 72]
    image = page["images"][0]
    assert image["bbox"] == [72, 100, 92, 120]
    header, data = image["data_url"].split(",", 1)
    assert header == "data:image/png;base64"
    assert pymupdf.Pixmap(b64decode(data)).pixel(0, 0) == (255, 0, 0)
    icon, = [image for image in page["images"] if "table_cell" in image]
    assert icon["table_cell"]["description"] == "Electrical hazard"
    assert icon["table_cell"]["column"] == 1

    for disabled in (("extract_links",), ("extract_images",), ("extract_links", "extract_images")):
        config = test_cfg.model_dump()
        config["parse"]["params"].update(dict.fromkeys(disabled, False))
        build_index(type(test_cfg).model_validate(config), pdfs=[path])
        current = read_jsonl(_parsed_paths()[0])[0]
        assert bool(current["links"]) == ("extract_links" not in disabled)
        assert bool(current["images"]) == ("extract_images" not in disabled)
        assert current["text"] == page["text"]
    assert len(_parsed_paths()) == 4


def test_model_detection():
    assert normalize_model("mfc l2880dw") == "MFC-L2880DW"
    assert find_models("(DCP-T830DW/MFC-T930DW) 출력") == ["DCP-T830DW", "MFC-T930DW"]
    assert is_model_only_line("DCP-T530DW/DCP-T535DW/")
    assert not is_model_only_line(">> DCP-T530DW 기타")
    assert find_models_in_query("mfcl2880dwxl 토너") == ["MFC-L2880DWXL"]
    assert find_models_in_query("T830DW 잉크", ["DCP-T830DW", "DCP-T835DW"]) == ["DCP-T830DW"]


def test_pdf_preview_renders_a_grouped_figure_once_with_crop_and_rotation(lab_env):
    path = lab_env / "data" / "pdfs" / "grouped_figure.pdf"
    with pymupdf.open() as artwork, pymupdf.open() as doc:
        illustration = artwork.new_page(width=80, height=60)
        illustration.draw_rect((5, 5, 75, 55), color=(0, 0, 0), width=3)
        raster = pymupdf.Pixmap(pymupdf.csRGB, 2, 2, bytes([255, 0, 0] * 4), False)
        illustration.insert_image(pymupdf.Rect(30, 20, 50, 40), pixmap=raster)
        page = doc.new_page(width=320, height=300)
        page.show_pdf_page(pymupdf.Rect(80, 70, 160, 130), artwork, 0)
        page.set_cropbox(pymupdf.Rect(27, 30, 210, 255))
        page.set_rotation(90)
        doc.save(path)

    from app import operators
    from app.core.parsing.pdf_assets import parsed_pdf_rows
    from app.operators.parse_ops import ParseContext

    op = operators.get("parse", "pymupdf")
    _, pages = op.fn(path, op.parse({}), ParseContext(pages=range(0, 1)))
    extracted, = parsed_pdf_rows(path, pages[:1], extract_links=False, extract_images=True)
    figure, = extracted["images"]
    assert figure["kind"] == "figure"
    assert figure["bbox"] == [53, 40, 133, 100]
    pixmap = pymupdf.Pixmap(b64decode(figure["data_url"].split(",", 1)[1]))
    assert pixmap.height > pixmap.width > 120  # Whole rotated figure, including its outline.
    assert pixmap.pixel(pixmap.width // 2, pixmap.height // 2) == (255, 0, 0)
    assert any(pixmap.pixel(12, y) == (0, 0, 0) for y in range(pixmap.height))


def test_every_extractor_is_registered_as_a_parse_operator():
    from app import operators
    from app.core.parsing.pymupdf_parser import EXTRACTORS
    from app.operators.parse_ops import BUILTIN

    assert set(BUILTIN) == set(EXTRACTORS)
    assert all(operators.get("parse", name).label == BUILTIN[name][0] for name in EXTRACTORS)
