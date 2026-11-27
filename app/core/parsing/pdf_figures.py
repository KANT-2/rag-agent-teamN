"""Locate complete PDF Form XObjects in page coordinates."""
from __future__ import annotations

from collections.abc import Iterator
from typing import BinaryIO

import pymupdf
from pdfminer.pdfdevice import PDFDevice
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.utils import MATRIX_IDENTITY, Matrix, Rect, apply_matrix_rect, mult_matrix


class _FormBounds(PDFDevice):
    def __init__(self, resources: PDFResourceManager, names: set[str]):
        super().__init__(resources)
        self.names = names
        self.transforms: list[Matrix | None] = []
        self.bounds: list[Rect] = []

    def begin_figure(self, name: str, bbox: Rect, matrix: Matrix) -> None:
        if not self.transforms and name in self.names and self.ctm is not None:
            self.bounds.append(apply_matrix_rect(mult_matrix(matrix, self.ctm), bbox))
        self.transforms.append(self.ctm)

    def end_figure(self, name: str) -> None:
        self.ctm = self.transforms.pop()


class PdfFigurePlacements:
    """쪽마다 Form XObject(여러 조각으로 그린 삽화)가 놓인 영역. PDF 구조는 처음 물을 때 한 번 읽는다."""

    def __init__(self, source: BinaryIO):
        self.source = source
        self._pages: list | None = None
        self.resources = PDFResourceManager()

    @property
    def pages(self) -> list:
        if self._pages is None:
            self._pages = list(PDFPage.create_pages(PDFDocument(PDFParser(self.source))))
        return self._pages

    def bounds(self, page: pymupdf.Page, names: set[str]) -> Iterator[pymupdf.Rect]:
        source = self.pages[page.number]
        device = _FormBounds(self.resources, names)
        PDFPageInterpreter(self.resources, device).render_contents(source.resources, source.contents, ctm=MATRIX_IDENTITY)

        # The content interpreter returns default PDF coordinates. Convert from
        # the visible CropBox to top-left coordinates before applying rotation.
        crop = pymupdf.Rect(source.cropbox) & pymupdf.Rect(source.mediabox)
        visible = page.rect * page.derotation_matrix
        if crop.is_empty:
            return
        sx, sy = visible.width / crop.width, visible.height / crop.height
        transform = pymupdf.Matrix(sx, 0, 0, -sy, -crop.x0 * sx, crop.y1 * sy)
        seen: set[tuple[float, ...]] = set()
        for bounds in device.bounds:
            rect = (pymupdf.Rect(bounds) * transform) & visible
            # A form covering the whole page is usually a page wrapper.
            if rect.width < 2 or rect.height < 2 or rect.get_area() >= visible.get_area() * 0.95:
                continue
            key = tuple(round(value, 2) for value in rect)
            if key not in seen:
                seen.add(key)
                yield rect
