"""데이터 화면(PDF 분석·청킹·임베딩)의 미리보기: 인덱스를 만들지 않고 한 쪽·몇 문장만 실행해 본다."""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
from typing import Any

from app import operators
from app.config import ChunkingSpec, PipelineConfig, Step
from app.core.chunking.chunkers import chunk_stats
from app.core.chunking.stream import DocStream, build_stream
from app.core.embedding.embedders import cosine_similarity_matrix
from app.core.parsing.pdf_assets import page_png, parsed_pdf_rows
from app.operators.embed_ops import get_embedder
from app.operators.parse_ops import ParseContext
from app.pipeline.chunk_levels import build_levels, level_stats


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
                raise KeyError("PDF 페이지 범위를 벗어났습니다.")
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


@lru_cache(maxsize=6)
def _stream(path: Path, modified_at: int, parse_json: str, skip_front_matter: bool) -> DocStream:
    """문서 전체 파싱 결과 (같은 파일·같은 파싱 설정이면 다시 쓰기). modified_at 은 캐시 키로만 쓴다."""
    step = Step.model_validate_json(parse_json)
    op = operators.get("parse", step.op)
    doc, pages = op.fn(path, op.parse(step.params), None)
    return build_stream(doc, pages, skip_front_matter=skip_front_matter)


def chunk_preview(path: Path, page: int, parse: Step, chunking: dict[str, Any]) -> dict[str, Any]:
    """문서 하나를 설정대로 잘라, 고른 쪽에 걸친 청크를 계층별로 보여 준다 (부모·자식 계보 포함)."""
    spec = ChunkingSpec.model_validate(chunking)
    # 청킹만 보므로 인덱스·검색은 맨 아래 계층의 BM25 하나로 둔다 (설정 검사를 통과하기 위한 최소 구성)
    cfg = PipelineConfig.model_validate({
        "parse": parse.model_dump(), "chunking": spec.model_dump(),
        "indexes": [{"name": "preview", "level": spec.levels[-1].name}],
        "retrieval": [{"name": "search", "retrievers": [{"op": "bm25", "params": {"index": "preview"}}]}]})
    stream = _stream(path, path.stat().st_mtime_ns, cfg.parse.model_dump_json(), cfg.chunking.skip_front_matter)
    units = build_levels(stream, cfg.chunking)
    levels = [lv.name for lv in cfg.chunking.levels]
    leaf = [u for u in units if u.level == levels[-1]]
    result: dict[str, Any] = {"stats": chunk_stats(leaf), "levels": levels, "level_stats": level_stats(units),
                              "parse": cfg.parse.model_dump(), "chunking": cfg.chunking.model_dump()}
    start = stream.page_starts.get(page)
    if start is None:  # 표지·목차처럼 청킹에서 뺀 쪽
        return {**result, "chunks": [], "by_level": {}, "page_text": "", "page_start": None}
    end = next((offset for number, offset in sorted(stream.page_starts.items()) if number > page), len(stream.text))
    visible = [u for u in units if u.char_start < end and u.char_end > start]
    by_level = {name: [u for u in visible if u.level == name] for name in levels}
    return {**result, "chunks": by_level[levels[-1]], "by_level": by_level, "page_text": stream.text[start:end],
            "page_start": start, "page_end": end}


def embedding_preview(texts: list[str], embed: Step, query: str | None, openai_api_key: str | None) -> dict[str, Any]:
    """문장 몇 개를 임베딩해 벡터와 서로의 코사인 유사도(질문이 있으면 질문과의 유사도)를 보여 준다."""
    embedder = get_embedder(embed.op, embed.params, openai_api_key=openai_api_key)
    vectors = embedder.embed_passages(texts)
    result: dict[str, Any] = {"model": embedder.name, "dim": embedder.dim, "vectors": vectors.tolist(),
                              "similarity": cosine_similarity_matrix(vectors, vectors).tolist()}
    if query:
        result["query_similarity"] = cosine_similarity_matrix(embedder.embed_query(query)[None, :], vectors)[0].tolist()
    return result
