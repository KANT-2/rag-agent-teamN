"""원본 PDF 와 데이터 화면(PDF 분석·청킹·임베딩·검색)의 미리보기·실행 기록."""
from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response

from app.api.deps import OpenAIKey, Owner, http_errors
from app.api.responses import pdf_image_response
from app.config import Step
from app.core.parsing.pdf_assets import page_png
from app.experiments import data_versions, lab_history, labs, version_jobs
from app.experiments.labs import DEFAULT_PARSE, ChunkPreview, EmbeddingPreview, PdfPreview, RetrievalPreview
from app.pipeline import previews
from app.pipeline.offline import list_pdfs, require_pdf

router = APIRouter()


@router.get("/documents")
def documents() -> list[str]:
    return [path.name for path in list_pdfs()]


@router.get("/documents/{filename}")
def document_metadata(filename: str) -> dict:
    with http_errors():
        return previews.document_metadata(require_pdf(filename))


@router.get("/documents/{filename}/pages/{page}/image", response_class=Response)
def document_page_image(filename: str, page: int, request: Request) -> Response:
    with http_errors():
        return pdf_image_response(request, page_png(require_pdf(filename), page))


@router.get("/documents/{filename}/pages/{page}")
def document_page(filename: str, page: int, parser: str = DEFAULT_PARSE.op,
                  include_image: bool = True, include_metadata: bool = True, extract_images: bool = False) -> dict:
    """기본 설정의 파서로 읽은 한 쪽 (Trace·검색 결과에서 원문 쪽을 볼 때)."""
    with http_errors():
        parse = Step(op=parser, params={"extract_images": extract_images})
        return previews.document_page(require_pdf(filename), page, parse,
                                      include_image=include_image, include_metadata=include_metadata)


@router.post("/labs/pdf")
def preview_pdf(req: PdfPreview, owner: Owner) -> dict:
    with http_errors():
        return labs.preview_pdf(req, owner)


@router.post("/labs/chunking")
def preview_chunks(req: ChunkPreview, owner: Owner) -> dict:
    with http_errors():
        return labs.preview_chunks(req, owner)


@router.post("/labs/embedding")
def preview_embeddings(req: EmbeddingPreview, key: OpenAIKey, owner: Owner) -> dict:
    with http_errors():
        return labs.preview_embeddings(req, key, owner)


@router.post("/labs/retrieval")
def preview_retrieval(req: RetrievalPreview, key: OpenAIKey, owner: Owner) -> dict:
    """답변 생성 없이 질문 처리·검색·후처리만 실행한다 (실행 기록은 runs 에도 남는다)."""
    with http_errors():
        return labs.preview_retrieval(req, key, owner)


@router.get("/labs/history/{stage}")
def lab_runs(stage: lab_history.LabStage, owner: Owner, offset: int = Query(0, ge=0),
             limit: int = Query(12, ge=1, le=50), reusable_pdf: bool = False) -> dict:
    return lab_history.list_runs(stage, owner, offset, limit, reusable_pdf=reusable_pdf and stage == "pdf")


@router.get("/labs/history/{stage}/result")
def lab_run(stage: lab_history.LabStage, kind: lab_history.HistoryKind, record_id: str, owner: Owner,
            pdf_page: int | None = Query(None, ge=1), offset: int = Query(0, ge=0),
            limit: int = Query(8, ge=1, le=50)) -> dict:
    with http_errors("실행 기록을 찾을 수 없습니다."):
        return labs.lab_run(stage, kind, record_id, owner, pdf_page, offset, limit)


@router.post("/data/versions/pdf", status_code=202)
def parse_version(req: data_versions.ParseVersion, owner: Owner) -> dict:
    with http_errors():
        return version_jobs.enqueue("pdf", req, owner)


@router.post("/data/versions/chunking", status_code=202)
def chunk_version(req: data_versions.ChunkVersion, owner: Owner) -> dict:
    with http_errors():
        return version_jobs.enqueue("chunking", req, owner)


@router.post("/data/versions/embedding", status_code=202)
def embedding_version(req: data_versions.EmbedVersion, owner: Owner, key: OpenAIKey) -> dict:
    with http_errors():
        return version_jobs.enqueue("embedding", req, owner, key)


@router.get("/data/versions/jobs/{job_id}")
def version_job(job_id: str, owner: Owner) -> dict:
    with http_errors():
        return version_jobs.status(job_id, owner)


@router.post("/data/versions/search")
def search_version(req: data_versions.VersionSearch, owner: Owner, key: OpenAIKey) -> dict:
    with http_errors():
        return data_versions.search(req, owner, key)
