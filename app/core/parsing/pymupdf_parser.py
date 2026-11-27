"""PDF Parsing.

입력: PDF 경로, 추출기 이름과 옵션, (선택) 페이지 범위
출력: Document 1개 + DocumentPage 목록

텍스트 추출기(parser)는 바꿔 끼울 수 있다. 문서 구조(TOC 섹션, 인쇄 페이지 라벨, 표지 모델 목록)는
추출기와 관계없이 PyMuPDF 로 읽어, 어떤 추출기를 써도 섹션·페이지 메타데이터가 같게 맞춰진다.
  - pymupdf     : get_text("blocks") 텍스트 블록 (기본)
  - pdfplumber  : 글자 배치로 만든 줄 단위 텍스트, 표는 pdfplumber 표 추출
  - pymupdf4llm : 쪽별 Markdown(제목 #, 목록, 굵게). 문단(빈 줄) 단위 블록

처리 과정
1. 문서 메타데이터, 표지 모델 목록, TOC(목차 북마크)를 읽는다.
2. 각 페이지를 텍스트 블록 단위로 추출한다 (get_text("blocks"): 위치 정보 포함).
3. 첫 블록이 "Home > ..." 이면 breadcrumb 으로 분리한다 (섹션 첫 페이지에만 있음).
4. 마지막 블록이 인쇄된 페이지 라벨과 같으면 꼬리말로 제거한다.
5. TOC 를 이용해 각 페이지의 섹션 경로를 결정한다 (섹션이 여러 페이지에 걸쳐도 유지).
6. (선택) 표를 추출해 Markdown 으로 변환한다. 표는 본문 텍스트에도 '셀 단위 줄바꿈'으로 섞여 있으므로
   Parsing Lab 에서 둘을 비교해 정보 손실을 관찰할 수 있다.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import re
import time
from pathlib import Path
from threading import Lock
from typing import Any, Callable

import pymupdf

from app.cancellation import checkpoint
from app.core.parsing.models_detect import find_models
from app.schemas.models import Document, DocumentPage, TableData

# The PDF table APIs and Markdown converter temporarily alter PyMuPDF globals.
table_extraction_lock = Lock()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def toc_section_map(doc: pymupdf.Document) -> dict[int, list[str]]:
    """PDF 페이지(1-based) → 섹션 경로. TOC 항목 시작 페이지부터 다음 항목 전까지 같은 섹션."""
    toc = doc.get_toc()
    starts: list[tuple[int, list[str]]] = []
    stack: list[str] = []
    for level, title, page in toc:
        stack = stack[: level - 1] + [title.strip()]
        # level 1 은 문서 제목이므로 경로에서 제외
        starts.append((page, stack[1:] if len(stack) > 1 else stack[:]))
    mapping: dict[int, list[str]] = {}
    current: list[str] = []
    idx = 0
    for p in range(1, doc.page_count + 1):
        while idx < len(starts) and starts[idx][0] <= p:
            current = starts[idx][1]
            idx += 1
        mapping[p] = current
    return mapping


class PageContent:
    """추출기가 돌려주는 한 쪽의 내용."""

    def __init__(self, raw: str, blocks: list[str], tables: Callable[[], list[TableData]]):
        self.raw, self.blocks, self.tables = raw, blocks, tables


_MD_MARK = re.compile(r"^[#>*_\-\s]+")


def _plain(block: str) -> str:
    """Markdown 표시를 뗀 비교용 문자열(머리말 경로·쪽 번호 판정에만 쓴다)."""
    return _MD_MARK.sub("", block).replace("**", "").replace("__", "").strip()


def _md_table(rows: list[list[Any]]) -> str:
    if not rows:
        return ""
    cells = [["" if c is None else str(c).replace("\n", " ") for c in row] for row in rows]
    head, body = cells[0], cells[1:]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(lines)


def _pymupdf_tables(page: pymupdf.Page, *, use_layout: bool | None = None) -> list[TableData]:
    with table_extraction_lock:
        tables = page.find_tables(**({} if use_layout is None else {"use_layout": use_layout})).tables
        text_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT) if use_layout is False else None
        out = []
        for table in tables:
            # 다른 Markdown 파서의 전역 텍스트 옵션에 영향받지 않고 모델명·오류 코드의 글자 순서를 보존한다.
            rows = ([[text_page.extractTextbox(pymupdf.Rect(cell)).strip() if cell else None for cell in row.cells]
                     for row in table.rows] if text_page is not None else table.extract())
            out.append(TableData(bbox=list(table.bbox), rows=rows,
                                 markdown=_md_table(rows) if text_page is not None else table.to_markdown(),
                                 headers=[str(name or "") for name in table.header.names],
                                 header_external=table.header.external))
        return out


class _PyMuPDFExtractor:
    def __init__(self, path: Path, doc: pymupdf.Document, pages: list[int]):
        self.doc = doc

    def page(self, pno: int) -> PageContent:
        page = self.doc[pno]
        text_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
        blocks = [b[4].strip() for b in page.get_text("blocks", textpage=text_page) if b[6] == 0]  # 6: block type (0=text)
        return PageContent(page.get_text(textpage=text_page), blocks, lambda: _pymupdf_tables(page))

    def close(self) -> None:
        pass


class _PdfPlumberExtractor:
    def __init__(self, path: Path, doc: pymupdf.Document, pages: list[int]):
        try:
            import pdfplumber
        except ImportError as exc:
            raise RuntimeError("pdfplumber 파서를 쓰려면 `pip install pdfplumber` 가 필요합니다") from exc
        self.pdf = pdfplumber.open(path)

    def page(self, pno: int) -> PageContent:
        page = self.pdf.pages[pno]
        raw = page.extract_text() or ""
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]

        def tables() -> list[TableData]:
            out = []
            for t in page.find_tables():
                rows = t.extract()
                out.append(TableData(bbox=list(t.bbox), rows=rows, markdown=_md_table(rows)))
            return out
        return PageContent(raw, lines, tables)

    def close(self) -> None:
        self.pdf.close()


@contextlib.contextmanager
def _quiet_pymupdf():
    """pymupdf4llm 은 안내 문구를 pymupdf.message 로 직접 출력한다. 추출하는 동안만 끈다."""
    original = pymupdf.message
    pymupdf.message = lambda *args, **kwargs: None
    try:
        yield
    finally:
        pymupdf.message = original


class _PyMuPDF4LLMExtractor:
    def __init__(self, path: Path, doc: pymupdf.Document, pages: list[int]):
        self.doc = doc
        # 라이브러리가 표준 출력에 남기는 안내(OCR 미설치 등)가 작업 로그를 어지럽히지 않게 막는다
        with (table_extraction_lock, contextlib.redirect_stdout(io.StringIO()),
              contextlib.redirect_stderr(io.StringIO()), _quiet_pymupdf()):
            try:
                import pymupdf4llm
            except ImportError as exc:
                raise RuntimeError("pymupdf4llm 파서를 쓰려면 `pip install pymupdf4llm` 가 필요합니다") from exc
            checkpoint()
            chunks = pymupdf4llm.to_markdown(doc, pages=pages, page_chunks=True, show_progress=False)
        self.markdown = {pages[i]: c.get("text", "") for i, c in enumerate(chunks)}

    def page(self, pno: int) -> PageContent:
        md = self.markdown.get(pno, "")
        blocks = [b.strip() for b in re.split(r"\n\s*\n", md) if b.strip()]
        page = self.doc[pno]
        return PageContent(md, blocks, lambda: _pymupdf_tables(page))

    def close(self) -> None:
        pass


EXTRACTORS = {"pymupdf": _PyMuPDFExtractor, "pdfplumber": _PdfPlumberExtractor, "pymupdf4llm": _PyMuPDF4LLMExtractor}


def parse_page(doc: pymupdf.Document, pno: int, document_id: str, source_file: str,
               section_map: dict[int, list[str]], content: PageContent | None = None, *,
               strip_breadcrumb: bool = True, extract_tables: bool = False) -> DocumentPage:
    t0 = time.perf_counter()
    page = doc[pno]
    errors: list[str] = []
    label = page.get_label() or str(pno + 1)
    content = content or _PyMuPDFExtractor(Path(source_file), doc, [pno]).page(pno)
    raw = content.raw
    texts = list(content.blocks)

    breadcrumb: list[str] = []
    if texts and _plain(texts[0]).startswith("Home"):
        bc = _plain(texts[0]).replace("\n", "")
        breadcrumb = [s.strip() for s in bc.split(">") if s.strip()]
        if strip_breadcrumb:
            texts = texts[1:]
    if texts and _plain(texts[-1]) == label:
        texts = texts[:-1]

    tables: list[TableData] = []
    if extract_tables:
        try:
            tables = content.tables()
        except Exception as e:  # 표 추출 실패는 페이지 실패가 아님
            errors.append(f"table_extraction: {e}")

    text = "\n".join(t for t in texts if t)
    if not text.strip():
        errors.append("empty_text")  # 이미지만 있는 페이지 등
    path = section_map.get(pno + 1, [])
    return DocumentPage(
        document_id=document_id, source_file=source_file, pdf_page=pno + 1, printed_page=label,
        breadcrumb=breadcrumb, section_path=path,
        section_title=(path[-1] if path else (breadcrumb[-1] if breadcrumb else "")),
        text=text, raw_text=raw, tables=tables, models_mentioned=find_models(text),
        parse_ms=(time.perf_counter() - t0) * 1000, errors=errors,
    )


def parse_pdf(path: Path, parser: str = "pymupdf", *, strip_breadcrumb: bool = True, extract_tables: bool = False,
              pages: range | None = None,
              progress: Callable[[int, int], None] | None = None) -> tuple[Document, list[DocumentPage]]:
    checkpoint()
    with pymupdf.open(path) as doc:
        document_id = path.stem
        toc = doc.get_toc()
        title = toc[0][1] if toc else (doc.metadata or {}).get("title") or path.stem
        cover_models = find_models(doc[0].get_text()) if doc.page_count else []
        section_map = toc_section_map(doc)
        document = Document(
            document_id=document_id, source_file=path.name, title=title, page_count=doc.page_count,
            sha256=file_sha256(path), document_models=cover_models,
        )
        rng = [p for p in (pages if pages is not None else range(doc.page_count)) if 0 <= p < doc.page_count]
        extractor = EXTRACTORS[parser](path, doc, rng)
        try:
            out = []
            for p in rng:
                checkpoint()
                out.append(parse_page(doc, p, document_id, path.name, section_map, extractor.page(p),
                                      strip_breadcrumb=strip_breadcrumb, extract_tables=extract_tables))
                if progress is not None:
                    progress(len(out), len(rng))
            checkpoint()
        finally:
            extractor.close()
    return document, out
