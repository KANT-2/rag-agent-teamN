"""데이터 실험의 미리보기 실행과 실행 기록 저장."""
from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, Field

from app.config import Step
from app.core.parsing.pdf_assets import page_count, page_png
from app.experiments import data_versions, lab_history
from app.pipeline import previews
from app.pipeline.offline import find_pdf, require_pdf
from app.pipeline.online import run_configured_query

DEFAULT_PARSE = Step(op="pymupdf")


class PdfPreview(BaseModel):
    filename: str
    page: int = Field(1, ge=1)
    parse: Step = DEFAULT_PARSE
    save: bool = True
    include_image: bool = True
    include_metadata: bool = True
    include_links: bool = True


def preview_pdf(req: PdfPreview, owner: str) -> dict:
    result = previews.document_page(
        require_pdf(req.filename), req.page, req.parse,
        include_links=req.save or req.include_links,
        include_image=req.save or req.include_image,
        include_metadata=req.save or req.include_metadata,
    )
    if req.save:
        inputs = req.model_dump(exclude={"save", "include_image", "include_metadata", "include_links"})
        result["history_id"] = lab_history.save("pdf", owner, f"{req.filename} · PDF {req.page}쪽", inputs, result)
    return result


class ChunkPreview(BaseModel):
    filename: str
    page: int = Field(1, ge=1)
    parse: Step = DEFAULT_PARSE
    chunking: dict[str, Any]
    save: bool = True


def preview_chunks(req: ChunkPreview, owner: str) -> dict:
    path = require_pdf(req.filename)
    if req.page > page_count(path):
        raise KeyError("PDF 페이지 범위를 벗어났습니다.")
    result = previews.chunk_preview(path, req.page, req.parse, req.chunking)
    if req.save:
        image = previews.png_data_url(page_png(path, req.page))
        inputs = {"filename": req.filename, "page": req.page, "parse": result["parse"], "chunking": result["chunking"]}
        result["history_id"] = lab_history.save("chunking", owner, f"{req.filename} · PDF {req.page}쪽", inputs,
                                                {**result, "image": image})
    return result


class EmbeddingPreview(BaseModel):
    texts: list[Annotated[str, Field(min_length=1, max_length=4000)]] = Field(min_length=1, max_length=32)
    embed: Step  # 임베딩 연산자 {"op", "params"}
    query: str | None = Field(default=None, min_length=1, max_length=4000)
    save: bool = True
    chunk_sources: list[data_versions.ChunkSource] = Field(default_factory=list, max_length=32)


def preview_embeddings(req: EmbeddingPreview, key: str | None, owner: str) -> dict:
    parents = data_versions.embedding_preview_parents(req.chunk_sources, req.texts, owner) if req.save else []
    result = previews.embedding_preview(req.texts, req.embed, req.query, key)
    if req.save:
        label = req.query or f"{result['model']} · 텍스트 {len(req.texts)}개"
        inputs = req.model_dump(exclude={"save"})
        result["history_id"] = lab_history.save("embedding", owner, label, {**inputs, "parents": parents}, result)
    return result


class RetrievalPreview(BaseModel):
    question: str = Field(min_length=1)
    index_version: str
    config: dict[str, Any] = {}
    quick: dict[str, Any] | None = None  # 빠른 조정 {method, top_k, rerank, model_filter}
    save: bool = True


def preview_retrieval(req: RetrievalPreview, key: str | None, owner: str) -> dict:
    """답변 생성 없이 질문 처리·검색·후처리만 실행한다 (실행 기록은 runs 에도 남는다)."""
    out = run_configured_query(
        req.question, req.index_version, req.config, owner, quick=req.quick, generate=False, openai_api_key=key,
    )
    if req.save and not out.get("error"):
        out["history_id"] = lab_history.save(
            "retrieval", owner, req.question,
            {"question": req.question, "index_version": req.index_version, "quick": req.quick},
            result_path=f"runs/{out['run_id']}.json")
    return out


def lab_run(stage: lab_history.LabStage, kind: lab_history.HistoryKind, record_id: str, owner: str,
            pdf_page: int | None, offset: int, limit: int, filename: str | None = None) -> dict:
    if stage == "retrieval":
        return lab_history.read_run(stage, owner, kind, record_id, pdf_page, offset, limit)
    source = data_versions.VersionRef(kind=kind, record_id=record_id, filename=filename)
    result = data_versions.detail(stage, owner, source, pdf_page, offset, limit)
    if stage == "pdf" and kind == "archive" and "page_count" not in result:
        path = find_pdf(result["source_file"])
        if path is not None:
            result["page_count"] = page_count(path)
    return result
