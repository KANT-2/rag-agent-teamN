"""Attach PDF links, images and complete figures to the downloadable page records."""
from __future__ import annotations

import re
from base64 import b64encode
from collections.abc import Iterator, Sequence
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path
from typing import Any

import pymupdf
from pdfminer.pdfexceptions import PDFException

from app.cancellation import checkpoint
from app.core.parsing.pdf_figures import PdfFigurePlacements
from app.core.parsing.pymupdf_parser import table_extraction_lock
from sqlalchemy.exc import NoResultFound
from app.schemas.models import DocumentPage


def _internal_links(page: pymupdf.Page, doc: pymupdf.Document, labels: dict[int, str]) -> Iterator[dict[str, Any]]:
    links = page.get_links()
    if not links:
        return
    text_page = page.get_textpage()
    for link in links:
        target = link.get("page", -1)
        if link["kind"] not in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED) or not 0 <= target < len(doc):
            continue
        number = target + 1
        if number not in labels:
            labels[number] = doc[target].get_label() or str(number)
        rect = link["from"]
        point = link.get("to")
        yield {
            "text": page.get_textbox(rect, textpage=text_page).strip(),
            "bbox": list(rect),
            "target_page": number,
            "target_printed_page": labels[number],
            "target_point": list(point) if isinstance(point, pymupdf.Point) else None,
        }


def _image_data(block: dict[str, Any]) -> str:
    data = block["image"]
    extension = block["ext"]
    mask = block.get("mask")
    if mask or extension not in ("png", "jpeg"):
        pixmap = pymupdf.Pixmap(data)
        if mask:
            if pixmap.alpha:
                pixmap = pymupdf.Pixmap(pixmap, 0)
            pixmap = pymupdf.Pixmap(pixmap, pymupdf.Pixmap(mask))
        if pixmap.colorspace and pixmap.colorspace.n > 3:
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)
        data = pixmap.tobytes("png")
        extension = "png"
    return f"data:image/{extension};base64,{b64encode(data).decode('ascii')}"


def _embedded_images(page: pymupdf.Page, errors: list[str]) -> Iterator[dict[str, Any]]:
    blocks = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_IMAGES | pymupdf.TEXT_MEDIABOX_CLIP)["blocks"]
    for block in blocks:
        if block["type"] != 1:
            continue
        try:
            data_url = _image_data(block)
        except (RuntimeError, ValueError) as exc:
            errors.append(f"image_extraction: {exc}")
            continue
        yield {"bbox": list(block["bbox"]), "data_url": data_url}


FIGURE_DPI = 160        # 삽화·표 그림을 잘라 그릴 해상도
COVERED_RATIO = 0.97    # 이만큼 겹치면 같은 그림으로 본다 (테두리 1px 차이 허용)


def _render_figure(page: pymupdf.Page, rect: pymupdf.Rect) -> str:
    clip = rect * page.rotation_matrix
    png = page.get_pixmap(dpi=FIGURE_DPI, clip=clip, annots=False).tobytes("png")
    return f"data:image/png;base64,{b64encode(png).decode('ascii')}"


def _covered(rect: pymupdf.Rect, regions: Sequence[pymupdf.Rect]) -> bool:
    area = rect.get_area()
    return area > 0 and any((rect & region).get_area() >= area * COVERED_RATIO for region in regions)


def _table_cell_images(page: pymupdf.Page) -> Iterator[tuple[list[str], int, dict[str, Any]]]:
    paths = page.get_drawings()
    shapes = [p["rect"] for p in paths if p["rect"].width > 1 and p["rect"].height > 1]
    if not shapes:
        return
    with table_extraction_lock:
        crop = page.cropbox
        try:
            tables = [(table.rows, table.extract()) for table in page.find_tables(paths=paths, use_layout=False).tables]
        finally:
            # PyMuPDF's table detector temporarily unrotates the page and may
            # reset a rotated page's CropBox while restoring its rotation.
            if page.cropbox != crop:
                page.set_cropbox(crop)
    for table_rows, table_values in tables:
        for row_number, (row, values) in enumerate(zip(table_rows, table_values), 1):
            values = [value or "" for value in values]
            description = " ".join(value.strip().replace("\n", " ") for value in values if value.strip())
            description = re.sub(r"\s+([.,])", r"\1", description)
            if not description:
                continue
            for column, (cell, value) in enumerate(zip(row.cells, values)):
                if cell is None or value.strip():
                    continue
                interior = pymupdf.Rect(cell) + (1, 1, -1, -1)
                contained = [shape for shape in shapes if interior.contains(shape)]
                if not contained:
                    continue
                region = pymupdf.Rect(contained[0])
                for shape in contained[1:]:
                    region.include_rect(shape)
                clip = (region + (-1, -1, 1, 1)) & interior
                yield values, column, {
                    "bbox": list(region),
                    "data_url": _render_figure(page, clip),
                    "table_cell": {"bbox": list(cell), "row": row_number, "column": column + 1,
                                   "description": description},
                }


def _row_key(values: list[str]) -> tuple[str, ...]:
    return tuple(re.sub(r"\s+|<br\s*/?>|\*\*", "", value).replace(r"\|", "|") for value in values)


def _with_table_images(markdown: str, cells: dict[tuple[str, ...], dict[int, str]]) -> str:
    lines = markdown.split("\n")
    for index, line in enumerate(lines):
        row = line.strip()
        if not row.startswith("|") or not row.endswith("|"):
            continue
        values = re.split(r"(?<!\\)\|", row[1:-1])
        for column, data_url in cells.get(_row_key(values), {}).items():
            values[column] = f"![표 그림]({data_url})"
            lines[index] = "|" + "|".join(values) + "|"
    return "\n".join(lines)


def _add_table_cell_images(page: pymupdf.Page, parsed: DocumentPage, record: dict[str, Any]) -> None:
    """빈 표 칸에 그려진 그림(경고 아이콘 등)을 잘라 images 에 더하고, Markdown 표의 그 칸에 그림을 넣는다."""
    cells: dict[tuple[str, ...], dict[int, str]] = {}
    try:
        for values, column, image in _table_cell_images(page):
            record["images"].append(image)
            cells.setdefault(_row_key(values), {})[column] = image["data_url"]
    except (RuntimeError, ValueError) as exc:
        record["errors"].append(f"table_image_extraction: {exc}")
    if not cells:
        return
    markdown = _with_table_images(parsed.raw_text, cells)
    if markdown != parsed.raw_text:
        record["markdown"] = markdown
    for table in record["tables"]:
        table["markdown"] = _with_table_images(table["markdown"], cells)


def _replace_with_figures(page: pymupdf.Page, placements: PdfFigurePlacements, record: dict[str, Any]) -> None:
    """여러 조각으로 그려진 삽화(Form XObject)를 한 장으로 그려 넣고, 그 안에 들어가는 조각 이미지는 뺀다."""
    names = {name for _, name, parent, _ in page.get_xobjects() if not parent}
    if not names:
        return
    try:
        table_regions = [pymupdf.Rect(img["table_cell"]["bbox"]) for img in record["images"] if "table_cell" in img]
        regions = [rect for rect in placements.bounds(page, names) if not _covered(rect, table_regions)]
        figures = [{"bbox": list(rect), "data_url": _render_figure(page, rect), "kind": "figure"} for rect in regions]
        record["images"] = figures + [img for img in record["images"]
                                      if "table_cell" in img or not _covered(pymupdf.Rect(img["bbox"]), regions)]
    except (PDFException, RuntimeError, ValueError) as exc:
        record["errors"].append(f"figure_extraction: {exc}")


def parsed_pdf_rows(path: Path, pages: Sequence[DocumentPage], *,
                    extract_links: bool = True, extract_images: bool = True) -> Iterator[dict[str, Any]]:
    """파싱한 쪽마다 저장할 행: 쪽 내용 + PDF 내부 링크 + 그림(내장 이미지·표 칸 그림·삽화)."""
    labels = {page.pdf_page: page.printed_page for page in pages}
    with pymupdf.open(path) as doc, (path.open("rb") if extract_images else nullcontext()) as source:
        placements = PdfFigurePlacements(source) if source is not None else None
        for parsed in pages:
            checkpoint()
            page = doc[parsed.pdf_page - 1]
            record = parsed.model_dump(mode="json")
            record["links"] = list(_internal_links(page, doc, labels)) if extract_links else []
            record["images"] = []
            if extract_images:
                record["images"] = list(_embedded_images(page, record["errors"]))
                _add_table_cell_images(page, parsed, record)
                _replace_with_figures(page, placements, record)
            yield record
        checkpoint()


PAGE_IMAGE_DPI = 90


def page_png(path: Path, page: int, dpi: int = PAGE_IMAGE_DPI) -> bytes:
    """PDF 한 쪽(1부터)을 PNG 로 그린다. 쪽 번호가 범위를 벗어나면 KeyError."""
    stat = path.stat()
    return _page_png(path, stat.st_mtime_ns, stat.st_size, page, dpi)


@lru_cache(maxsize=48)
def _page_png(path: Path, modified_at: int, size: int, page: int, dpi: int) -> bytes:
    with pymupdf.open(path) as pdf:
        if not 1 <= page <= len(pdf):
            raise NoResultFound("PDF 페이지 범위를 벗어났습니다.")
        return pdf[page - 1].get_pixmap(dpi=dpi).tobytes("png")


def page_count(path: Path) -> int:
    with pymupdf.open(path) as pdf:
        return len(pdf)
