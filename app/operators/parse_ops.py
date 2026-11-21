"""파싱 연산자 (slot="parse"). 문서 구조(목차 섹션·쪽 라벨)는 어느 파서든 PyMuPDF 로 같게 읽는다."""
from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from app.config import ParseConfig
from app.core.parsing.pymupdf_parser import parse_pdf
from app.operators import operator


class PdfParams(BaseModel):
    extract_tables: bool = Field(False, title="표 추출", description="느립니다. 표를 따로 Markdown 으로 저장합니다.")
    strip_breadcrumb: bool = Field(True, title="머리말 경로 제거", description="쪽 위의 'Home > …' 경로를 본문에서 뺍니다.")
    # 기본 동작은 직렬화에서 생략해 기존 설정·인덱스 ID를 유지한다.
    extract_links: bool = Field(True, exclude_if=bool, title="내부 링크 저장",
                                description="PDF 안에서 이동할 쪽과 좌표를 추출물에 저장합니다.")
    extract_images: bool = Field(True, exclude_if=bool, title="그림 추출",
                                 description="PDF의 내장 이미지, 전체 삽화, 표 셀 그림을 추출물에 저장합니다.")


def parse_config(op: str, params: dict) -> ParseConfig | None:
    """기본 파서면 ParseConfig (캐시 키·산출물 경로를 예전과 같게)."""
    return ParseConfig(parser=op, **params) if op in BUILTIN else None


def _make(name: str, label: str, desc: str):
    @operator("parse", name, label, PdfParams, desc)
    def _parse(path: Path, p: PdfParams, ctx=None):
        return parse_pdf(path, ParseConfig(parser=name, **p.model_dump()))
    return _parse


BUILTIN = {
    "pymupdf": ("PyMuPDF 블록", "텍스트 블록 단위로 뽑습니다. 빠르고 기본값입니다."),
    "pdfplumber": ("글자 배치 줄 (pdfplumber)", "글자 위치로 줄을 다시 만듭니다. 2단 배치에 강합니다."),
    "pymupdf4llm": ("Markdown (pymupdf4llm)", "제목·목록을 Markdown 으로 표시합니다."),
}
for _n, (_l, _d) in BUILTIN.items():
    _make(_n, _l, _d)
