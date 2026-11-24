"""구조 보존 파싱과 Codex 등 외부 도구의 PDF 분석 결과 직접 입력."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import pymupdf
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.cancellation import checkpoint
from app.core.parsing.models_detect import find_models, is_model_only_line
from app.core.parsing.pymupdf_parser import _pymupdf_tables, parse_pdf
from app.core.parsing.structured import content_kind, group_procedures, render_blocks
from app.operators import operator
from app.operators._input import input_schema
from app.operators.parse_ops import ParseContext, PdfParams
from app.schemas.models import ContentBlock


class LayoutParams(PdfParams):
    extract_tables: bool = Field(True, title="표 추출", description="표의 각 행에 열 제목을 붙여 본문에 넣습니다.")
    group_steps: bool = Field(True, title="연속 절차 묶기")


@operator("parse", "layout", "구조 보존 (표·절차)", LayoutParams,
          "좌표 순서로 본문을 읽고, 표는 열 제목을 반복한 행으로 바꿉니다. 표 셀의 모델명을 절차 헤더로 쓰지 않습니다.")
def layout(path: Path, p: LayoutParams, ctx: ParseContext | None = None):
    document, pages = parse_pdf(path, strip_breadcrumb=p.strip_breadcrumb, extract_tables=False,
                                pages=ctx.pages if ctx else None, progress=ctx.progress if ctx else None)
    with pymupdf.open(path) as pdf:
        active_models = None
        previous_section = None
        for page in pages:
            checkpoint()
            native = pdf[page.pdf_page - 1]
            if page.section_path != previous_section:
                active_models = None
                previous_section = page.section_path
            if p.extract_tables:
                try:
                    page.tables = _pymupdf_tables(native, use_layout=False)
                except Exception as error:
                    page.errors.append(f"table_extraction: {error}")
            tables = [pymupdf.Rect(table.bbox) for table in page.tables]
            placed: list[tuple[float, float, ContentBlock]] = []
            text_page = native.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
            for item in native.get_text("dict", textpage=text_page, sort=True)["blocks"]:
                if item.get("type") != 0:
                    continue
                # 표 안의 글자를 본문에 중복해서 넣지 않는다. 블록 일부만 표와 겹쳐도 나머지 줄은 보존한다.
                lines = []
                for line in item["lines"]:
                    rect = pymupdf.Rect(line["bbox"])
                    if any(rect.get_area() and (rect & table).get_area() / rect.get_area() > .5 for table in tables):
                        continue
                    text = "".join(span["text"] for span in line["spans"]).strip()
                    footer = text == page.printed_page and rect.y0 > native.rect.height * .94
                    if text and not footer and not (p.strip_breadcrumb and text.startswith("Home")):
                        lines.append(text)
                if not lines:
                    continue
                text = "\n".join(lines)
                if is_model_only_line(text):
                    active_models = find_models(text)
                kind = "heading" if text == page.section_title else content_kind(text)
                block = ContentBlock(text=text, kind=kind, bbox=tuple(item["bbox"]),
                                     applicable_models=active_models)
                placed.append((item["bbox"][1], item["bbox"][0], block))
            for index, table in enumerate(page.tables):
                if not table.rows:
                    continue
                headers = [str(cell or "").replace("\n", " ").strip() or f"열 {i + 1}"
                           for i, cell in enumerate(table.headers or table.rows[0])]
                for row in (table.rows if table.header_external else table.rows[1:]):
                    values = [(headers[i] if i < len(headers) else f"열 {i + 1}", str(cell or "").strip())
                              for i, cell in enumerate(row)]
                    text = "\n".join(f"{name}: {value}" for name, value in values if value)
                    if text:
                        models = list(dict.fromkeys(model for name, value in values if "모델" in name or "model" in name.lower()
                                                    for model in find_models(value)))
                        block = ContentBlock(kind="table_row", text=text, bbox=tuple(table.bbox),
                                             group_id=f"table-{page.pdf_page}-{index}", applicable_models=models or [])
                        # 동일 표의 행 순서가 안정적으로 유지되도록 Python의 안정 정렬을 사용한다.
                        placed.append((table.bbox[1], table.bbox[0], block))
            blocks = [entry[2] for entry in sorted(placed, key=lambda entry: entry[:2])]
            if p.group_steps:
                blocks = group_procedures(blocks)
            if blocks:
                page.blocks, page.text = blocks, render_blocks(blocks)
    return document, pages


class ManualPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_file: str = Field(min_length=1)
    pdf_page: int = Field(ge=1)
    text: str | None = None
    section_path: list[str] | None = None
    blocks: list[ContentBlock] = []

    @model_validator(mode="after")
    def content(self):
        if not self.blocks and not (self.text or "").strip():
            raise ValueError("페이지마다 text 또는 blocks를 입력하세요.")
        if self.blocks and self.text is not None and self.text != render_blocks(self.blocks):
            raise ValueError("blocks가 있으면 text는 생략하세요. 본문은 블록에서 생성합니다.")
        return self


class ManualPages(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pages: list[ManualPage] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_pages(self):
        keys = [(page.source_file, page.pdf_page) for page in self.pages]
        if len(keys) != len(set(keys)):
            raise ValueError("같은 문서의 PDF 페이지를 중복 입력할 수 없습니다.")
        return self


MANUAL_PARSE_EXAMPLE = json.dumps({"pages": [{
    "source_file": "laser_dcpl2508dw.pdf", "pdf_page": 630, "section_path": ["부록", "비품"],
    "blocks": [{"kind": "table_row", "text": "종류: 대용량 토너\n제품 코드: TN2560XL\n예상 출력량: 약 3,000페이지",
                "applicable_models": ["DCP-L2640DW"], "conditions": ["기타 국가", "A4/Letter 단면"]}]
}]}, ensure_ascii=False, indent=2)


class ManualParseParams(PdfParams):
    content: str = Field("", title="PDF 분석 결과 (JSON)",
                         description="Luna 등 외부 도구가 만든 pages JSON을 붙여 넣으세요. source_file은 선택한 PDF의 정확한 파일명, pdf_page는 1부터입니다.",
                         json_schema_extra={"x-widget": "json", "x-example": MANUAL_PARSE_EXAMPLE,
                                            "x-json-schema": input_schema(ManualPages)})
    base_parser: Literal["pymupdf", "pdfplumber", "pymupdf4llm"] = Field("pymupdf", title="미입력 페이지 파서")
    missing_pages: Literal["keep", "error"] = Field("keep", title="미입력 페이지",
                                                     description="keep은 자동 파싱을 유지하고, error는 빠진 페이지를 오류로 표시합니다.")

    unmatched_files: Literal["error", "keep"] = Field("error", title="파일명 불일치",
                                                       description="error는 입력에 현재 PDF가 없으면 중단합니다. 여러 PDF 중 일부만 수정할 때는 keep을 선택하세요.")

    @field_validator("content")
    @classmethod
    def valid_content(cls, value: str) -> str:
        if value.strip():
            ManualPages.model_validate_json(value)
        return value


@operator("parse", "manual", "직접 입력 (외부 PDF 분석)", ManualParseParams,
          "Codex·Luna가 분석한 페이지 본문이나 구조화 블록을 JSON으로 입력합니다. 원본 PDF와 페이지·출처를 연결합니다.")
def manual_parse(path: Path, p: ManualParseParams, ctx: ParseContext | None = None):
    if not p.content.strip():
        raise ValueError("PDF 분석 결과 JSON을 입력하세요.")
    supplied = [page for page in ManualPages.model_validate_json(p.content).pages if page.source_file == path.name]
    if not supplied and p.unmatched_files == "error":
        raise ValueError(f"입력 JSON에 {path.name}의 페이지가 없습니다. source_file을 확인하세요.")
    with pymupdf.open(path) as pdf:
        count = pdf.page_count
    if any(page.pdf_page > count for page in supplied):
        raise ValueError(f"{path.name}: PDF 페이지는 1~{count} 범위여야 합니다.")
    by_page = {page.pdf_page: page for page in supplied}
    document, pages = parse_pdf(path, p.base_parser, strip_breadcrumb=p.strip_breadcrumb,
                                extract_tables=p.extract_tables, pages=ctx.pages if ctx else None,
                                progress=ctx.progress if ctx else None)
    for page in pages:
        replacement = by_page.get(page.pdf_page)
        if replacement is None:
            if p.missing_pages == "error":
                raise ValueError(f"{path.name}: PDF {page.pdf_page}쪽의 분석 결과가 없습니다.")
            continue
        if replacement.section_path is not None:
            page.section_path = replacement.section_path
            page.section_title = page.section_path[-1] if page.section_path else ""
        page.blocks = replacement.blocks
        page.text = render_blocks(page.blocks) if page.blocks else replacement.text.strip()
        page.models_mentioned = find_models(page.text)
        page.tables = []  # 자동 파싱의 표를 수정된 본문에 잘못 연결하지 않는다.
        page.errors = [error for error in page.errors if error != "empty_text"]
    return document, pages
