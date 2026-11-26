"""구조 보존 파싱과 Codex 등 외부 도구의 PDF 분석 결과 직접 입력."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import pymupdf
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.cancellation import checkpoint
from app.core.parsing.models_detect import find_models, model_scope_markers
from app.core.parsing.pymupdf_parser import _pymupdf_tables, parse_pdf
from app.operators._parsing_provenance import audit_page, manual_provenance, validate_source_sha256
from app.core.parsing.structured import content_kind, group_procedures, render_blocks, table_blocks
from app.core.parsing.table_detection import detect_tables
from app.operators import operator
from app.operators._input import input_schema
from app.operators.parse_ops import ParseContext, PdfParams
from app.schemas.models import ContentBlock, PageRole, ParsingProvenance
from app.storage import input_blobs
from app.storage.input_blobs import InputRef


class LayoutParams(PdfParams):
    scope_policy: Literal["brother_models_v1", "none"] | None = Field(
        None, exclude_if=lambda value: value is None, title="범위 추론 정책",
        description="none은 제품명 추론을 하지 않습니다. 생략하면 기존 모델 정책을 유지합니다.")
    extract_tables: bool = Field(True, title="표 추출", description="표의 각 행에 열 제목을 붙여 본문에 넣습니다.")
    table_detection: Literal["ruled", "verified"] = Field("ruled", exclude_if=lambda v: v == "ruled", title="표 인식 방식",
        description="셀 좌표·열 정렬 검증은 머리글 아래 가로선이 이어지는 표와 열이 반복 정렬된 무테 표도 찾습니다.",
        json_schema_extra={"x-option-labels": {"ruled": "기본 괘선 인식", "verified": "셀 좌표·열 정렬 검증"}})
    group_steps: bool = Field(True, title="연속 절차 묶기")
    table_header_mode: Literal["auto", "first_row", "none"] = Field(
        "auto", title="표 머리글",
        description="auto는 확인 가능한 열 이름만 사용하고 나머지는 첫 행도 보존합니다. first_row는 첫 행을 열 이름으로, none은 모든 행을 데이터로 읽습니다.")


@operator("parse", "layout", "구조 보존 (표·절차)", LayoutParams,
          "좌표 순서로 본문을 읽고, 표는 열 제목을 반복한 행으로 바꿉니다. 표 셀의 모델명을 절차 헤더로 쓰지 않습니다.")
def layout(path: Path, p: LayoutParams, ctx: ParseContext | None = None):
    document, pages = parse_pdf(path, strip_breadcrumb=p.strip_breadcrumb, extract_tables=False,
                                pages=ctx.pages if ctx else None, progress=ctx.progress if ctx else None)
    if p.scope_policy == "none":
        document = document.model_copy(update={"document_models": []})
        pages = [page.model_copy(update={"models_mentioned": []}) for page in pages]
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
                    if p.table_detection == "verified":
                        page.tables, warnings = detect_tables(native)
                        page.fidelity_warnings.extend(warnings)
                    else:
                        page.tables = _pymupdf_tables(native, use_layout=False)
                except Exception as error:
                    page.errors.append(f"table_extraction: {error}")
            tables = [pymupdf.Rect(table.bbox) for table in page.tables]
            placed: list[tuple[float, float, ContentBlock]] = []
            text_page = native.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
            check_chars = bool(tables) and p.table_detection == "verified"
            for item in native.get_text("rawdict" if check_chars else "dict", textpage=text_page, sort=True)["blocks"]:
                if item.get("type") != 0:
                    continue
                # 표 안의 글자를 본문에 중복해서 넣지 않는다. 블록 일부만 표와 겹쳐도 나머지 줄은 보존한다.
                lines = []
                for line in item["lines"]:
                    rect = pymupdf.Rect(line["bbox"])
                    if check_chars:
                        text = "".join(char["c"] for span in line["spans"] for char in span["chars"]
                                       if not any(table.x0 <= (char["bbox"][0] + char["bbox"][2]) / 2 < table.x1
                                                  and table.y0 <= (char["bbox"][1] + char["bbox"][3]) / 2 < table.y1
                                                  for table in tables)).strip()
                    else:
                        if any(rect.get_area() and (rect & table).get_area() / rect.get_area() > .5 for table in tables):
                            continue
                        text = "".join(span["text"] for span in line["spans"]).strip()
                    footer = text == page.printed_page and rect.y0 > native.rect.height * .94
                    if text and not footer and not (p.strip_breadcrumb and text.startswith("Home")):
                        lines.append(text)
                if not lines:
                    continue
                text = "\n".join(lines)
                markers = [] if p.scope_policy == "none" else model_scope_markers(text)
                models = active_models
                if markers:
                    active_models = markers[-1][1]
                    # 복수 헤더/중간 헤더가 있는 블록은 스트림에서 정확한 문자 경계로 나눈다.
                    models = markers[0][1] if len(markers) == 1 and markers[0][0] == 0 else None
                kind = "heading" if text == page.section_title else content_kind(text)
                block = ContentBlock(text=text, kind=kind, bbox=tuple(item["bbox"]),
                                     applicable_models=models)
                placed.append((item["bbox"][1], item["bbox"][0], block))
            for index, table in enumerate(page.tables):
                for block in table_blocks(table, page.pdf_page, index, header_mode=p.table_header_mode):
                    if p.scope_policy == "none":
                        block = block.model_copy(update={"applicable_models": None})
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
    provenance: ParsingProvenance | None = Field(default=None, exclude_if=lambda value: value is None)
    page_role: PageRole | None = Field(default=None, exclude_if=lambda value: value is None)
    import_metadata: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)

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
    section_path_policy: Literal["source", "validate", "manual"] = Field(
        "source", title="섹션 경로",
        description="source는 원본 PDF 목차를 사용합니다. validate는 외부 경로와 목차가 다르면 중단합니다. manual은 외부 경로를 명시적으로 우선합니다. 목차 없는 문서는 외부 경로를 유지합니다.")
    content: str = Field("", title="PDF 분석 결과 (JSON)",
                         description="Luna 등 외부 도구가 만든 pages JSON을 붙여 넣으세요. source_file은 선택한 PDF의 정확한 파일명, pdf_page는 1부터입니다.",
                         exclude_if=lambda value: value == "",
                         json_schema_extra={"x-widget": "json", "x-example": MANUAL_PARSE_EXAMPLE,
                                            "x-json-schema": input_schema(ManualPages), "x-stored-in": "content_ref"})
    content_ref: InputRef | None = Field(None, title="저장된 PDF 분석 결과", json_schema_extra={"x-hidden": True})
    base_parser: Literal["pymupdf", "pdfplumber", "pymupdf4llm"] = Field("pymupdf", title="미입력 페이지 파서")
    missing_pages: Literal["keep", "error"] = Field("keep", title="미입력 페이지",
                                                     description="keep은 자동 파싱을 유지하고, error는 빠진 페이지를 오류로 표시합니다.")

    unmatched_files: Literal["error", "keep"] = Field("error", title="파일명 불일치",
                                                       description="error는 입력에 현재 PDF가 없으면 중단합니다. 여러 PDF 중 일부만 수정할 때는 keep을 선택하세요.")

    @model_validator(mode="after")
    def stored_content(self):
        # 붙여 넣은 원문은 검사 후 한 번만 저장하고 참조만 남긴다 (설정마다 원문이 복사되지 않게).
        if self.content.strip():
            ManualPages.model_validate_json(self.content)
            self.content_ref = InputRef.model_validate(input_blobs.put(self.content))
            self.content = ""
        elif self.content_ref is not None:
            input_blobs.validate(self.content_ref, ManualPages)
        return self

    def pages_json(self) -> str:
        return input_blobs.get(self.content_ref) if self.content_ref is not None else ""


@operator("parse", "manual", "직접 입력 (외부 PDF 분석)", ManualParseParams,
          "Codex·Luna가 분석한 페이지 본문이나 구조화 블록을 JSON으로 입력합니다. 원본 PDF와 페이지·출처를 연결합니다.")
def manual_parse(path: Path, p: ManualParseParams, ctx: ParseContext | None = None):
    if p.content_ref is None:
        raise ValueError("PDF 분석 결과 JSON을 입력하세요.")
    supplied = [page for page in ManualPages.model_validate_json(p.pages_json()).pages if page.source_file == path.name]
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
    # Validate every declared source for this PDF, including a preview's unselected pages.
    for replacement in supplied:
        if replacement.provenance is not None:
            validate_source_sha256(document, replacement.provenance.source_sha256, pdf_page=replacement.pdf_page)
    for index, page in enumerate(pages):
        replacement = by_page.get(page.pdf_page)
        if replacement is None:
            if p.missing_pages == "error":
                raise ValueError(f"{path.name}: PDF {page.pdf_page}쪽의 분석 결과가 없습니다.")
            continue
        page.section_path = reconcile_section_path(page.section_path, replacement.section_path, p.section_path_policy,
                                                   source_file=page.source_file, pdf_page=page.pdf_page)
        page.section_title = page.section_path[-1] if page.section_path else ""
        page.blocks = [
            block.model_copy(update={"section_path": reconcile_section_path(
                page.section_path, block.section_path, p.section_path_policy,
                source_file=page.source_file, pdf_page=page.pdf_page)})
            if block.section_path is not None else block
            for block in replacement.blocks
        ]
        page.text = render_blocks(page.blocks) if page.blocks else replacement.text.strip()
        page.models_mentioned = find_models(page.text)
        page.tables = []  # 자동 파싱의 표를 수정된 본문에 잘못 연결하지 않는다.
        page.errors = [error for error in page.errors if error != "empty_text"]
        if replacement.page_role is not None:
            page.page_role = replacement.page_role
        if replacement.import_metadata is not None:
            page.import_metadata = replacement.import_metadata
        if replacement.provenance is not None:
            page.parsing_provenance = manual_provenance(document, page, replacement.provenance)
        pages[index] = audit_page(document, page)
    return document, pages


def reconcile_section_path(source: list[str], supplied: list[str] | None, policy: str = "source", *,
                           source_file: str = "", pdf_page: int | None = None) -> list[str]:
    """외부 페이지 본문을 보존하면서 원본의 1-based 목차 연결을 독립적으로 관리한다."""
    if supplied is None:
        return list(source)
    if not source or policy == "manual":
        return list(supplied)
    if policy == "validate" and source != supplied:
        raise ValueError(f"{source_file}: PDF {pdf_page}쪽의 section_path가 원본 목차와 다릅니다.")
    return list(source)
