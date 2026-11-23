"""원본 PDF 와 데이터 화면(PDF 분석·청킹·임베딩·검색)의 미리보기·실행 기록."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import OpenAIKey, Owner, http_errors, pdf_image_response
from app.config import Step
from app.core.parsing.pdf_assets import page_count, page_png
from app.experiments import lab_history
from app.pipeline import previews
from app.pipeline.offline import find_pdf, list_pdfs
from app.pipeline.online import run_query
from app.pipeline.resolve import config_for_index

router = APIRouter()
DEFAULT_PARSE = Step(op="pymupdf")


def _pdf(filename: str) -> Path:
    path = find_pdf(filename)
    if path is None:
        raise KeyError("PDF를 찾을 수 없습니다.")
    return path


@router.get("/documents")
def documents() -> list[str]:
    return [path.name for path in list_pdfs()]


@router.get("/documents/{filename}")
def document_metadata(filename: str) -> dict:
    with http_errors():
        return previews.document_metadata(_pdf(filename))


@router.get("/documents/{filename}/pages/{page}/image", response_class=Response)
def document_page_image(filename: str, page: int, request: Request) -> Response:
    with http_errors():
        return pdf_image_response(request, _pdf(filename), page)


@router.get("/documents/{filename}/pages/{page}")
def document_page(filename: str, page: int, parser: str = DEFAULT_PARSE.op,
                  include_image: bool = True, include_metadata: bool = True, extract_images: bool = False) -> dict:
    """기본 설정의 파서로 읽은 한 쪽 (Trace·검색 결과에서 원문 쪽을 볼 때)."""
    with http_errors():
        parse = Step(op=parser, params={"extract_images": extract_images})
        return previews.document_page(_pdf(filename), page, parse,
                                      include_image=include_image, include_metadata=include_metadata)


# ---------------------------------------------------------------------------
# 데이터 화면 미리보기. save=true 면 내 실행 기록(lab_runs)에 남긴다.
# ---------------------------------------------------------------------------
class PdfPreview(BaseModel):
    filename: str
    page: int = Field(1, ge=1)
    parse: Step = DEFAULT_PARSE
    save: bool = True
    include_image: bool = True
    include_metadata: bool = True
    include_links: bool = True


@router.post("/labs/pdf")
def preview_pdf(req: PdfPreview, owner: Owner) -> dict:
    with http_errors():
        result = previews.document_page(_pdf(req.filename), req.page, req.parse, include_links=req.save or req.include_links,
                                        include_image=req.save or req.include_image,
                                        include_metadata=req.save or req.include_metadata)
    if req.save:
        result["history_id"] = lab_history.save("pdf", owner, f"{req.filename} · PDF {req.page}쪽",
                                                req.model_dump(exclude={"save", "include_image", "include_metadata", "include_links"}), result)
    return result


class ChunkPreview(BaseModel):
    filename: str
    page: int = Field(1, ge=1)
    parse: Step = DEFAULT_PARSE
    chunking: dict[str, Any]
    save: bool = True


@router.post("/labs/chunking")
def preview_chunks(req: ChunkPreview, owner: Owner) -> dict:
    with http_errors():
        path = _pdf(req.filename)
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


@router.post("/labs/embedding")
def preview_embeddings(req: EmbeddingPreview, key: OpenAIKey, owner: Owner) -> dict:
    with http_errors():
        result = previews.embedding_preview(req.texts, req.embed, req.query, key)
    if req.save:
        label = req.query or f"{result['model']} · 텍스트 {len(req.texts)}개"
        result["history_id"] = lab_history.save("embedding", owner, label, req.model_dump(exclude={"save"}), result)
    return result


class RetrievalPreview(BaseModel):
    question: str = Field(min_length=1)
    index_version: str
    config: dict[str, Any] = {}
    quick: dict[str, Any] | None = None  # 빠른 조정 {method, top_k, rerank, model_filter}
    save: bool = True


@router.post("/labs/retrieval")
def preview_retrieval(req: RetrievalPreview, key: OpenAIKey, owner: Owner) -> dict:
    """답변 생성 없이 질문 처리·검색·후처리만 실행한다 (실행 기록은 runs 에도 남는다)."""
    with http_errors():
        cfg, notes = config_for_index(req.config, req.index_version, req.quick)
    out = run_query(req.question, cfg, req.index_version, owner, generate=False, openai_api_key=key)
    if req.save and not out.get("error"):
        out["history_id"] = lab_history.save(
            "retrieval", owner, req.question,
            {"question": req.question, "index_version": req.index_version, "quick": req.quick},
            result_path=f"runs/{out['run_id']}.json")
    return {**out, "config_notes": notes}


@router.get("/labs/history/{stage}")
def lab_runs(stage: lab_history.LabStage, owner: Owner, offset: int = Query(0, ge=0),
             limit: int = Query(12, ge=1, le=50)) -> dict:
    return lab_history.list_runs(stage, owner, offset, limit)


@router.get("/labs/history/{stage}/result")
def lab_run(stage: lab_history.LabStage, kind: lab_history.HistoryKind, record_id: str, owner: Owner,
            pdf_page: int | None = Query(None, ge=1), offset: int = Query(0, ge=0),
            limit: int = Query(8, ge=1, le=50)) -> dict:
    with http_errors("실행 기록을 찾을 수 없습니다."):
        result = lab_history.read_run(stage, owner, kind, record_id, pdf_page, offset, limit)
    if stage == "pdf" and kind == "archive":
        path = find_pdf(result["source_file"])
        if path is not None:
            result["page_count"] = page_count(path)
    return result
