"""문서 → 선형 텍스트 스트림 + 세그먼트 메타데이터.

청킹 알고리즘은 '문자열'만 자르고, 메타데이터(페이지, 섹션, 적용 모델)는 이 스트림의
세그먼트 정보에서 오프셋으로 역추적한다. 덕분에 어떤 청킹 방식을 쓰든
"이 청크는 어떤 원문(페이지/구간)에서 만들어졌는가?" 에 항상 답할 수 있다.

세그먼트 경계
- 페이지가 바뀔 때
- 모델 블록 헤더(한 줄 전체가 모델명) 를 만나 적용 모델이 바뀔 때
- 섹션이 바뀔 때 (모델 블록 상태 초기화)
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.core.parsing.models_detect import find_models, is_model_only_line
from app.core.parsing.structured import block_text
from app.schemas.models import Document, DocumentPage, ModelScopeBasis

FRONT_MATTER_TITLES = {"목차"}


@dataclass
class Segment:
    start: int
    end: int
    pdf_page: int
    printed_page: str
    section_path: list[str]
    models: list[str]
    basis: ModelScopeBasis
    kind: str = "paragraph"
    conditions: tuple[str, ...] = ()
    group_id: str | None = None


@dataclass
class DocStream:
    document: Document
    text: str
    segments: list[Segment] = field(default_factory=list)
    section_starts: list[int] = field(default_factory=list)  # 섹션 시작 오프셋 (section 청킹용)
    section_paths: list[list[str]] = field(default_factory=list)  # section_starts 와 같은 순서의 섹션 경로
    page_starts: dict[int, int] = field(default_factory=dict)  # pdf_page → 시작 오프셋


def _join_wrapped_model_lines(lines: list[str]) -> list[str]:
    """'A/B/C/' 다음 줄 'D/E' 처럼 줄바꿈된 모델 헤더를 한 줄로 합친다."""
    out: list[str] = []
    for ln in lines:
        if out and out[-1].rstrip().endswith("/") and is_model_only_line(ln) and is_model_only_line(out[-1]):
            out[-1] = out[-1].rstrip() + ln.strip()
        else:
            out.append(ln)
    return out


def build_stream(document: Document, pages: list[DocumentPage], skip_front_matter: bool = True) -> DocStream:
    parts: list[str] = []
    segments: list[Segment] = []
    section_starts: list[int] = []
    section_paths: list[list[str]] = []
    page_starts: dict[int, int] = {}
    pos = 0
    prev_section: tuple[str, ...] | None = None
    block_models: list[str] | None = None
    default_models = list(document.document_models)

    for page in pages:
        section = tuple(page.section_path)
        if skip_front_matter and (page.pdf_page == 1 or not section or section[0] in FRONT_MATTER_TITLES):
            continue
        if section != prev_section:
            section_starts.append(pos)
            section_paths.append(list(section))
            block_models = None  # 새 섹션 → 모델 블록 초기화
            prev_section = section
        page_starts[page.pdf_page] = pos

        if page.blocks:
            # 구조화 결과의 명시적 블록 경계를 쓴다. 표 셀의 모델명을 뒤 본문의 조건으로 해석하지 않는다.
            for block in page.blocks:
                piece = block_text(block) + "\n\n"
                models = block.applicable_models
                basis = "explicit" if models else "unknown" if models is not None else (
                    "document_default" if default_models else "unknown")
                path = block.section_path if block.section_path is not None else page.section_path
                if section_paths and path != section_paths[-1]:
                    section_starts.append(pos)
                    section_paths.append(list(path))
                prev_section = tuple(path)
                segments.append(Segment(pos, pos + len(piece), page.pdf_page, page.printed_page,
                                        list(path), list(default_models if models is None else models), basis,
                                        block.kind, tuple(block.conditions), block.group_id))
                parts.append(piece)
                pos += len(piece)
            continue

        lines = _join_wrapped_model_lines(page.text.split("\n"))
        seg_start = pos
        for ln in lines:
            if is_model_only_line(ln):
                # 모델 블록 헤더 → 현재까지를 세그먼트로 닫고 새 범위 시작
                if pos > seg_start:
                    segments.append(_seg(seg_start, pos, page, block_models, default_models))
                block_models = find_models(ln)
                seg_start = pos
            piece = ln + "\n"
            parts.append(piece)
            pos += len(piece)
        if pos > seg_start:
            segments.append(_seg(seg_start, pos, page, block_models, default_models))

    return DocStream(document=document, text="".join(parts), segments=segments,
                     section_starts=section_starts, section_paths=section_paths, page_starts=page_starts)


def _seg(start: int, end: int, page: DocumentPage, block_models: list[str] | None, default: list[str]) -> Segment:
    if block_models:
        return Segment(start, end, page.pdf_page, page.printed_page, list(page.section_path), block_models, "explicit")
    return Segment(start, end, page.pdf_page, page.printed_page, list(page.section_path), default,
                   "document_default" if default else "unknown")


def segments_for_span(stream: DocStream, start: int, end: int) -> list[Segment]:
    return [s for s in stream.segments if s.start < end and s.end > start]
