"""데이터 화면(PDF 분석·청킹·임베딩)의 미리보기: 인덱스를 만들지 않고 한 쪽·몇 문장만 실행해 본다."""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
from typing import Any

from app import operators
from app.config import Step
from app.core.parsing.pdf_assets import page_png, parsed_pdf_rows
from sqlalchemy.exc import NoResultFound
from app.operators.parse_ops import ParseContext


def png_data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def document_metadata(path: Path) -> dict[str, Any]:
    import pymupdf

    with pymupdf.open(path) as pdf:
        rect = pdf[0].rect if pdf.page_count else None
        toc = pdf.get_toc()
        return {
            "title": toc[0][1] if toc else (pdf.metadata or {}).get("title") or path.stem,
            "page_count": pdf.page_count,
            "toc": toc,
            "page_ratio": rect.width / rect.height if rect and rect.height else 0.707,
        }


def document_page(path: Path, page: int, parse: Step, *, include_links: bool = False,
                  include_image: bool = True, include_metadata: bool = True) -> dict[str, Any]:
    """PDF 한 쪽을 파싱 연산자로 읽은 결과 + 쪽 그림 + 목차 (+ 그림·내부 링크)."""
    if not include_image and not include_metadata and parse.params.get("extract_images") is False:
        stat = path.stat()
        return _text_preview(path, stat.st_mtime_ns, stat.st_size, page, parse.model_dump_json(), include_links)
    return _render_document_page(path, page, parse, include_links, include_image, include_metadata)


@lru_cache(maxsize=48)
def _text_preview(path: Path, modified_at: int, size: int, page: int, parse_json: str,
                  include_links: bool) -> dict[str, Any]:
    """같은 문서·쪽·파싱 설정의 작은 응답을 재사용한다."""
    return _render_document_page(path, page, Step.model_validate_json(parse_json), include_links, False, False)


def _render_document_page(path: Path, page: int, parse: Step, include_links: bool, include_image: bool,
                          include_metadata: bool) -> dict[str, Any]:
    import pymupdf

    image = page_png(path, page) if include_image else None
    if image is None:
        with pymupdf.open(path) as pdf:
            if not 1 <= page <= pdf.page_count:
                raise NoResultFound("PDF 페이지 범위를 벗어났습니다.")
    op = operators.get("parse", parse.op)
    options = op.parse(parse.params)
    document, pages = op.fn(path, options, ParseContext(pages=range(page - 1, page)))
    selected = next((entry for entry in pages if entry.pdf_page == page), None)
    if selected is None:
        raise ValueError("선택한 파서가 이 쪽의 결과를 반환하지 않았습니다.")
    result: dict[str, Any] = {"page": selected}
    if include_metadata:
        with pymupdf.open(path) as pdf:
            result.update(document=document, toc=pdf.get_toc())
    if image is not None:
        result["image"] = png_data_url(image)
    extract_images = getattr(options, "extract_images", False)
    extract_links = include_links and getattr(options, "extract_links", True)
    if extract_images or extract_links:
        extracted, = parsed_pdf_rows(path, [selected], extract_links=extract_links, extract_images=extract_images)
        if extract_images:
            result.update({key: extracted[key] for key in ("images", "markdown") if key in extracted})
        if include_links:
            result["links"] = extracted["links"]
    return result
