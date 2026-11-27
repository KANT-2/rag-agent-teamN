"""파싱 연산자 (slot="parse"). 문서 구조(목차 섹션·쪽 라벨)는 어느 파서든 PyMuPDF 로 같게 읽는다."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from app.core.parsing.pymupdf_parser import parse_pdf
from app.operators import operator


@dataclass(frozen=True)
class ParseContext:
    """파싱 연산자에 넘기는 실행 정보. pages 가 있으면 그 쪽(0부터)만 읽어도 된다 (미리보기용)."""
    pages: range | None = None
    progress: Callable[[int, int], None] | None = None


class PdfParams(BaseModel):
    extract_tables: bool = Field(False, title="표 추출", description="느립니다. 표를 따로 Markdown 으로 저장합니다.")
    strip_breadcrumb: bool = Field(True, title="머리말 경로 제거", description="쪽 위의 'Home > …' 경로를 본문에서 뺍니다.")
    extract_links: bool = Field(True, title="내부 링크 저장",
                                description="PDF 안에서 이동할 쪽과 좌표를 추출물에 저장합니다.")
    extract_images: bool = Field(True, title="그림 추출",
                                 description="PDF의 내장 이미지, 전체 삽화, 표 셀 그림을 추출물에 저장합니다.")


# 파서 이름 → (라벨, 설명). pymupdf_parser.EXTRACTORS 의 이름과 같아야 한다 (tests/test_parsing.py 가 확인한다)
BUILTIN = {
    "pymupdf": ("PyMuPDF 블록", "텍스트 블록 단위로 뽑습니다. 빠르고 기본값입니다."),
    "pdfplumber": ("글자 배치 줄 (pdfplumber)", "글자 위치로 줄을 다시 만듭니다. 2단 배치에 강합니다."),
    "pymupdf4llm": ("Markdown (pymupdf4llm)", "제목·목록을 Markdown 으로 표시합니다."),
}


def _register(name: str, label: str, description: str) -> None:
    @operator("parse", name, label, PdfParams, description)
    def _parse(path: Path, p: PdfParams, ctx: ParseContext | None = None):
        return parse_pdf(path, name, strip_breadcrumb=p.strip_breadcrumb, extract_tables=p.extract_tables,
                         pages=ctx.pages if ctx else None, progress=ctx.progress if ctx else None)


for _name, (_label, _description) in BUILTIN.items():
    _register(_name, _label, _description)
