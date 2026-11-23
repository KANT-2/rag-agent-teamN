"""같은 출처에서 제공하는 웹 화면용 API."""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

import pymupdf
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from pydantic import ValidationError

from app import operators
from app.api.auth import current_owner, google_settings, google_user, require_same_origin
from app.config import (ROOT, ChunkConfig, ChunkingSpec, EmbedConfig, ParseConfig, PipelineConfig, Step,
                        get_settings, index_version_id, v1_to_v2)
from app.core.chunking.chunkers import chunk_stats
from app.core.chunking.levels import build_levels, level_stats
from app.core.chunking.stream import DocStream, build_stream
from app.core.embedding.embedders import cosine_similarity_matrix, get_embedder
from app.core.generation.providers import openai_model_catalog
from app.core.parsing.pdf_assets import parsed_pdf_rows
from app.core.parsing.pymupdf_parser import parse_pdf
from app.evaluation.dataset import list_datasets
from app.experiments import lab_history
from app.experiments.runner import set_answer_judgement
from app.operators.parse_ops import parse_config
from app.pipeline.index_store import index_is_visible, rows_for_chunks, vector_provenance
from app.storage import cache
from app.pipeline.offline import list_pdfs
from app.storage import db
from app.storage.artifacts import import_legacy_artifacts, list_artifacts, read_array, read_bytes, read_json, read_jsonl
from app.workers.worker import list_jobs

web = APIRouter()
public = APIRouter()
Category = Literal["runs", "experiments", "traces", "indexes", "parsed"]
MIME_TYPES = {".json": "application/json", ".jsonl": "application/x-ndjson", ".npy": "application/octet-stream"}


def browser_access(request: Request) -> None:
    google = google_settings(request)
    if google is not None:
        if not google_user(request):
            raise HTTPException(401, "Google 로그인이 필요합니다.")
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            require_same_origin(request, google)


def openai_key(x_openai_api_key: str | None = Header(None)) -> str | None:
    if x_openai_api_key and (not x_openai_api_key.isascii() or not x_openai_api_key.isprintable()
                            or any(char.isspace() for char in x_openai_api_key)):
        raise HTTPException(400, "공백 없이 OpenAI API 키를 입력하세요.")
    return x_openai_api_key


OpenAIKey = Annotated[str | None, Depends(openai_key)]
Owner = Annotated[str | None, Depends(current_owner)]


@public.get("/session")
def session(request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    google = google_settings(request)
    info = {
        "authentication_required": google is not None,
        "server_openai": bool(get_settings().openai_api_key),
    }
    if google is not None:
        user = google_user(request)
        info.update(google_enabled=True, google_user=user["email"] if user else None)
    return info


@web.get("/overview")
def overview() -> dict:
    conn = db.get_conn()
    counts = conn.execute(
        "SELECT (SELECT COUNT(*) FROM index_versions) AS indexes, "
        "(SELECT COUNT(*) FROM experiments) AS experiments, (SELECT COUNT(*) FROM runs) AS runs"
    ).fetchone()
    job_counts = {row["status"]: row["n"] for row in conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")}
    return {**dict(counts), "documents": len(list_pdfs()), "jobs": list_jobs(10), "job_counts": job_counts}


@web.get("/cache")
def cache_stats() -> dict:
    """단계별 캐시 항목 수·크기·적중 수·아낀 시간·비용."""
    stages = cache.stats()
    return {"stages": stages, "total": {
        "entries": sum(s["entries"] or 0 for s in stages), "bytes": sum(s["bytes"] or 0 for s in stages),
        "hits": sum(s["hits"] or 0 for s in stages), "saved_ms": round(sum(s["saved_ms"] or 0 for s in stages), 1),
        "saved_cost": round(sum(s["saved_cost"] or 0 for s in stages), 6)}}


@web.delete("/cache")
def cache_clear(stage: Literal["pdf_parsing", "embedding", "index", "query_embedding", "retrieval", "reranking",
                               "llm_generation", "summary"] | None = None) -> dict:
    """캐시 비우기. stage 를 주면 그 단계만. (인덱스 자체는 지우지 않는다)"""
    return {"stage": stage, "deleted": cache.clear(stage)}


@web.get("/config/schema")
def config_schema() -> dict:
    """파이프라인 설정의 JSON Schema. 웹 설정 폼이 항목·선택지·허용 범위를 여기서 읽어 서버와 같은 기준으로 검증한다."""
    return PipelineConfig.model_json_schema()


@web.get("/indexes/{index_version}/vectors/{row}")
def index_vector(index_version: str, row: int, owner: Owner = None) -> dict:
    """벡터 한 행(0부터)의 출처: 청크, 문서·쪽·섹션·문자 위치, 적용 모델, 임베딩에 넣은 텍스트."""
    if not index_is_visible(index_version, owner):
        raise HTTPException(404, "인덱스를 찾을 수 없습니다.")
    try:
        return vector_provenance(index_version, [row])[0]
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except IndexError as exc:
        raise HTTPException(416, str(exc)) from exc


@web.get("/indexes/{index_version}/provenance")
def index_provenance(index_version: str, chunk_id: Annotated[list[str], Query(max_length=200)],
                     owner: Owner = None) -> list[dict]:
    """청크 ID 들 → 벡터 행과 출처 (Trace 결과 목록 등에서 한 번에 조회)."""
    if not index_is_visible(index_version, owner):
        raise HTTPException(404, "인덱스를 찾을 수 없습니다.")
    try:
        return vector_provenance(index_version, rows_for_chunks(index_version, chunk_id))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc


@web.get("/config/default")
def default_config() -> dict:
    return PipelineConfig.from_yaml(ROOT / "configs" / "baseline.yaml").model_dump()


@web.get("/operators")
def operator_catalog() -> dict:
    """등록된 연산자(기법) 목록과 칸 설명. 화면은 이것으로 '단계 추가' 목록과 파라미터 폼을 그린다."""
    from app.config import SKELETON

    return {"slots": operators.slots(), "operators": operators.catalog(),
            "skeleton": [{"key": k, "slot": slot, "kind": kind} for k, slot, kind in SKELETON]}


@web.get("/config/presets")
def config_presets() -> list[dict]:
    """자주 쓰는 연산자 조합. 파싱·임베딩·생성 설정은 기본 설정(configs/baseline.yaml)에서 가져온다."""
    from app.pipeline.presets import presets

    return presets(PipelineConfig.from_yaml(ROOT / "configs" / "baseline.yaml"))


class PresetRequest(BaseModel):
    config: dict[str, Any] = {}


@web.post("/config/presets")
def config_presets_for(req: PresetRequest) -> list[dict]:
    """지금 편집 중인 설정의 파싱·임베딩·생성 값을 유지한 채 프리셋 구조만 적용한 결과."""
    from app.pipeline.presets import presets

    try:
        base = PipelineConfig.model_validate(req.config)
    except (ValidationError, ValueError):
        base = PipelineConfig.from_yaml(ROOT / "configs" / "baseline.yaml")
    return presets(base)


def _readable_errors(exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors(include_url=False):
        msg = str(e["msg"]).removeprefix("Value error, ")
        loc = ".".join(str(x) for x in e["loc"] if not str(x).startswith("function-"))
        out.append(f"{loc}: {msg}" if loc and not msg.startswith(("청킹", "인덱스", "검색", "후처리", "파싱", "질문",
                                                                     "문맥", "프롬프트", "답변", "검증")) else msg)
    return out


class ResolveRequest(BaseModel):
    config: dict[str, Any] = {}
    quick: dict[str, Any] | None = None
    index_version: str | None = None  # 주면 인덱스 부분을 그 인덱스의 것으로 맞춘다 (질의 실행 화면)
    # all = 전체 검사 / offline = 인덱스 부분만 편집 중 (검색 단계는 인덱스 구조에 맞는 기본값으로 바꿔 검사)
    # chunking = 청킹 계층만 편집 중 (Chunking Lab: 맨 아래 계층을 미리보기 인덱스로)
    scope: Literal["all", "offline", "chunking"] = "all"


@web.post("/config/resolve")
def resolve_config(req: ResolveRequest) -> dict:
    """설정 검사 + 기본값 채우기 + 해시·인덱스 버전. 화면이 편집 중에 불러 '어디가 왜 틀렸는지', '쓸 인덱스가 있는지'를 보여 준다.
    잘못된 설정도 200 으로 errors 를 돌려준다."""
    from app.pipeline.offline import get_index_row, latest_index_version, list_pdfs
    from app.pipeline.presets import apply_quick

    from app.pipeline.index_store import index_pipeline
    from app.pipeline.presets import bind_to_index

    notes: list[str] = []
    data = req.config
    try:
        if req.scope != "all":
            from app.pipeline.presets import default_online

            data = PipelineConfig.model_validate(data).model_dump() if not isinstance(data.get("chunking"), dict) else dict(data)
            if req.scope == "chunking":
                leaf = data["chunking"]["levels"][-1]["name"]
                data["indexes"] = [{"name": "preview", "level": leaf, "represent": {"op": "text"}, "embedder": None}]
            data.update(default_online(data))
            data["post"] = []
        cfg = PipelineConfig.model_validate(data)
        if req.index_version:
            row = get_index_row(req.index_version)
            if row is None or row["work_id"] is not None:
                return {"ok": False, "errors": [f"인덱스 {req.index_version} 가 없습니다"]}
            cfg, notes = bind_to_index(cfg, index_pipeline(row))
        if req.quick:
            cfg = apply_quick(cfg, **req.quick)
    except ValidationError as exc:
        return {"ok": False, "errors": _readable_errors(exc)}
    except ValueError as exc:
        return {"ok": False, "errors": [str(exc)]}
    iv, status = None, None
    pdfs = list_pdfs()
    if pdfs:
        iv = latest_index_version(index_version_id(cfg, _dataset_version_cached(
            tuple((p.name, p.stat().st_mtime_ns) for p in pdfs))))
        row = get_index_row(iv)
        status = row["status"] if row else None
    return {"ok": True, "errors": [], "notes": notes, "config": cfg.model_dump(), "config_hash": cfg.config_hash(),
            "index_version": iv, "index_status": status, "legacy": cfg.legacy() is not None,
            "levels": [lv.name for lv in cfg.chunking.levels], "indexes": [ix.name for ix in cfg.indexes]}


@lru_cache(maxsize=4)
def _dataset_version_cached(files: tuple) -> str:
    from app.pipeline.offline import dataset_version, list_pdfs

    return dataset_version(list_pdfs())


@web.get("/llm/models")
def llm_models(response: Response, key: OpenAIKey = None) -> dict:
    """실행에 사용할 API 키의 모델 목록."""
    response.headers["Cache-Control"] = "no-store"
    return openai_model_catalog(openai_api_key=key)


@web.post("/llm/models/refresh")
def refresh_llm_models(response: Response, key: OpenAIKey = None) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return openai_model_catalog(openai_api_key=key, refresh=True)


@web.get("/datasets")
def datasets() -> list[str]:
    return list_datasets()


_TRACE_ROWS = (
    "WITH t AS (SELECT trace_id, MIN(start_time) AS started_at, MIN(run_id) AS run_id, "
    "MIN(stage_type) AS stage_type, COUNT(*) AS stages, MAX(status = 'error') AS has_error, "
    "MAX(CASE WHEN parent_stage_id IS NULL THEN duration_ms END) AS total_ms "
    "FROM stage_traces GROUP BY trace_id) "
    "SELECT t.*, r.question, r.experiment_id, r.status AS run_status, r.index_version"
    " FROM t LEFT JOIN runs r ON r.run_id = t.run_id"
    " LEFT JOIN work_traces p ON p.trace_id=t.trace_id LEFT JOIN rag_work w ON w.work_id=p.work_id"
)


@web.get("/traces")
def traces(response: Response, limit: Annotated[int, Query(ge=1, le=200)] = 100, offset: Annotated[int, Query(ge=0)] = 0,
           search: str = "", source: Literal["all", "manual", "experiment", "index"] = "all",
           errors_only: bool = False, owner: Owner = None) -> list[dict]:
    """Trace 목록(최근 순). 질문·오류 여부·전체 시간을 함께 준다. 전체 건수는 X-Total-Count 헤더."""
    where, params = ["(p.work_id IS NULL OR w.owner=?)"], [owner]
    if source == "manual":
        where.append("t.stage_type = 'online' AND r.experiment_id IS NULL")
    elif source == "experiment":
        where.append("r.experiment_id IS NOT NULL")
    elif source == "index":
        where.append("t.stage_type = 'offline'")
    if search.strip():
        where.append("r.question LIKE ?")
        params.append(f"%{search.strip()}%")
    if errors_only:
        where.append("(t.has_error = 1 OR r.status = 'error')")
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    total = db.get_conn().execute(f"SELECT COUNT(*) FROM ({_TRACE_ROWS}{clause})", tuple(params)).fetchone()[0]
    response.headers["X-Total-Count"] = str(total)
    return db.query(f"{_TRACE_ROWS}{clause} ORDER BY t.started_at DESC LIMIT ? OFFSET ?", (*params, limit, offset))


@web.get("/artifacts")
def artifacts(category: Category, search: str = "", limit: int = Query(50, ge=1, le=100),
              offset: int = Query(0, ge=0), owner: Owner = None) -> list[dict]:
    return list_artifacts(category, search.strip(), limit=limit, offset=offset, owner=owner)


def _artifact_suffix(path: str, owner: str | None) -> str:
    if not db.get_conn().execute(
        "SELECT 1 FROM artifacts a LEFT JOIN rag_work w ON w.work_id=a.work_id "
        "WHERE a.path=? AND (a.work_id IS NULL OR w.owner=?)", (path, owner),
    ).fetchone():
        raise HTTPException(404, "저장된 산출물을 찾을 수 없습니다.")
    return Path(path).suffix


@web.get("/artifacts/item")
def artifact_item(path: str, row: int = Query(1, ge=1), owner: Owner = None) -> dict:
    suffix = _artifact_suffix(path, owner)
    result: dict[str, Any] = {"path": path, "format": suffix[1:], "rows": None, "shape": None, "dtype": None}
    if suffix == ".json":
        result["data"] = read_json(path)
    else:
        data = read_jsonl(path) if suffix == ".jsonl" else read_array(path)
        if suffix == ".npy":
            result.update(shape=list(data.shape), dtype=str(data.dtype))
        result["rows"] = len(data)
        if row > max(1, len(data)):
            raise HTTPException(416, "산출물 행 범위를 벗어났습니다.")
        result["data"] = data[row - 1] if len(data) else None
        if suffix == ".npy" and result["data"] is not None:
            result["data"] = result["data"].tolist()
    return result


@web.get("/artifacts/download")
def artifact_download(path: str, owner: Owner = None) -> Response:
    suffix = _artifact_suffix(path, owner)
    return Response(read_bytes(path), media_type=MIME_TYPES[suffix],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(Path(path).name)}"})


@web.post("/artifacts/import")
def artifact_import() -> dict[str, int]:
    return {"count": import_legacy_artifacts()}


class Judgement(BaseModel):
    run_id: str
    correct: bool | None


@web.post("/experiments/{experiment_id}/judgements")
def judge(experiment_id: str, judgement: Judgement) -> dict:
    try:
        return set_answer_judgement(experiment_id, judgement.run_id, judgement.correct)
    except KeyError as exc:
        raise HTTPException(404, "실험 문항을 찾을 수 없습니다.") from exc


@web.get("/documents")
def documents() -> list[str]:
    return [path.name for path in list_pdfs()]


def _pdf(filename: str) -> Path:
    for path in list_pdfs():
        if path.name == filename:
            return path
    raise HTTPException(404, "PDF를 찾을 수 없습니다.")


def pdf_page_png(pdf: pymupdf.Document, page: int) -> bytes:
    if not 1 <= page <= len(pdf):
        raise HTTPException(404, "PDF 페이지 범위를 벗어났습니다.")
    return pdf[page - 1].get_pixmap(dpi=90).tobytes("png")


@web.get("/documents/{filename}/pages/{page}/image", response_class=Response)
def document_page_image(filename: str, page: int) -> Response:
    with pymupdf.open(_pdf(filename)) as pdf:
        return Response(pdf_page_png(pdf, page), media_type="image/png", headers={"Cache-Control": "private, no-cache"})


@web.get("/documents/{filename}/pages/{page}")
def document_page(filename: str, page: int, strip_breadcrumb: bool = True, extract_tables: bool = False,
                  parser: str = "pymupdf",
                  extract_images: bool = False) -> dict:
    return _document_page(filename, page, _pdf_step(parser, strip_breadcrumb, extract_tables, extract_images))


def _pdf_step(parser: str, strip_breadcrumb: bool, extract_tables: bool, extract_images: bool) -> Step:
    return Step(op=parser, params={"strip_breadcrumb": strip_breadcrumb, "extract_tables": extract_tables,
                                   "extract_images": extract_images})


def _document_page(filename: str, page: int, step: Step, *, include_links: bool = False) -> dict:
    path = _pdf(filename)
    with pymupdf.open(path) as pdf:
        image = pdf_page_png(pdf, page)
        toc = pdf.get_toc()
    try:
        op = operators.get("parse", step.op)
        options = op.parse(step.params)
        cfg = parse_config(step.op, options.model_dump())
        if cfg is None:
            document, pages = op.fn(path, options, None)
        else:
            document, pages = parse_pdf(path, cfg, pages=range(page - 1, page))
    except (KeyError, RuntimeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    selected = next((entry for entry in pages if entry.pdf_page == page), None)
    if selected is None:
        raise HTTPException(422, "선택한 파서가 이 쪽의 결과를 반환하지 않았습니다.")
    result = {"document": document, "page": selected, "toc": toc,
              "image": "data:image/png;base64," + base64.b64encode(image).decode("ascii")}
    extract_images = getattr(options, "extract_images", False)
    extract_links = include_links and getattr(options, "extract_links", True)
    if extract_images or extract_links:
        extracted, = parsed_pdf_rows(path, [selected], extract_links=extract_links, extract_images=extract_images)
        if extract_images:
            result.update({key: extracted[key] for key in ("images", "markdown") if key in extracted})
        if include_links:
            result["links"] = extracted["links"]
    return result


class PDFPreview(BaseModel):
    filename: str
    page: int = Field(1, ge=1)
    strip_breadcrumb: bool = True
    extract_tables: bool = False
    parser: str = "pymupdf"
    extract_images: bool = False
    parse: Step | None = None
    save: bool = True


@web.post("/labs/pdf")
def preview_pdf(req: PDFPreview, request: Request) -> dict:
    step = req.parse or _pdf_step(req.parser, req.strip_breadcrumb, req.extract_tables, req.extract_images)
    result = _document_page(req.filename, req.page, step, include_links=req.save or req.parse is not None)
    if req.save:
        inputs = req.model_dump(exclude={"save"}, exclude_none=True)
        result["history_id"] = lab_history.save("pdf", current_owner(request), f"{req.filename} · PDF {req.page}쪽", inputs, result)
    return result


@web.get("/labs/history/{stage}")
def lab_runs(stage: lab_history.LabStage, request: Request, offset: int = Query(0, ge=0),
             limit: int = Query(12, ge=1, le=50)) -> dict:
    return lab_history.list_runs(stage, current_owner(request), offset, limit)


@web.get("/labs/history/{stage}/result")
def lab_run(stage: lab_history.LabStage, kind: lab_history.HistoryKind, record_id: str, request: Request,
            pdf_page: int | None = Query(None, ge=1), offset: int = Query(0, ge=0), limit: int = Query(8, ge=1, le=50)) -> dict:
    try:
        result = lab_history.read_run(stage, current_owner(request), kind, record_id, pdf_page, offset, limit)
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(404, "실행 기록을 찾을 수 없습니다.") from exc
    if stage == "pdf" and kind == "archive":
        try:
            with pymupdf.open(_pdf(result["source_file"])) as pdf:
                result["page_count"] = len(pdf)
        except HTTPException:
            pass
    return result


@lru_cache(maxsize=6)
def _stream(path: Path, modified_at: int, parse_json: str = "{}", skip_front_matter: bool = True) -> DocStream:
    step = Step.model_validate_json(parse_json)
    op = operators.get("parse", step.op)
    doc, pages = op.fn(path, op.parse(step.params), None)
    return build_stream(doc, pages, skip_front_matter=skip_front_matter)


class ChunkPreview(BaseModel):
    filename: str
    page: int = Field(default=1, ge=1)
    parse: dict[str, Any] | ParseConfig = {}  # 파싱 연산자 {"op", "params"} (예전 {"parser": …} 도 받음)
    chunking: dict[str, Any] | None = None  # 청킹 계층 설정 (v2)
    chunk: ChunkConfig | None = None        # 예전 v1 청킹 설정


@web.post("/labs/chunking")
def preview_chunks(req: ChunkPreview, request: Request = None) -> dict:
    """한 문서를 설정대로 잘라, 고른 쪽에 걸친 청크를 계층별로 보여 준다 (부모·자식 계보 포함)."""
    path = _pdf(req.filename)
    with pymupdf.open(path) as pdf:
        if req.page > len(pdf):
            raise HTTPException(404, "PDF 페이지 범위를 벗어났습니다.")
    if isinstance(req.parse, ParseConfig):
        req.parse = req.parse.model_dump()
    try:
        if req.chunking is not None:
            chunking = ChunkingSpec.model_validate(req.chunking)
            parse = Step.model_validate(req.parse) if "op" in req.parse else Step.model_validate(
                v1_to_v2({"parse": req.parse})["parse"])
            cfg = PipelineConfig.model_validate({"version": 2, "parse": parse.model_dump(), "chunking": chunking.model_dump(),
                                                 "indexes": [{"name": "preview", "level": chunking.levels[-1].name,
                                                              "represent": {"op": "text"}}],
                                                 "retrieval": [{"name": "search", "retrievers": [
                                                     {"op": "bm25", "params": {"index": "preview"}}]}]})
        else:
            v2 = v1_to_v2({"parse": req.parse, "chunk": (req.chunk or ChunkConfig()).model_dump()})
            cfg = PipelineConfig.model_validate(v2)
    except ValidationError as exc:
        raise HTTPException(422, "; ".join(_readable_errors(exc))) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        stream = _stream(path, path.stat().st_mtime_ns, cfg.parse.model_dump_json(), cfg.chunking.skip_front_matter)
    except RuntimeError as exc:
        raise HTTPException(422, str(exc)) from exc
    legacy = cfg.legacy_index()
    units = build_levels(stream, cfg.chunking, legacy.chunk if legacy else None)
    levels = [lv.name for lv in cfg.chunking.levels]
    leaf = [u for u in units if u.level == levels[-1]]
    stats = level_stats(units)
    start = stream.page_starts.get(req.page)
    if start is None:
        result = {"stats": chunk_stats(leaf), "levels": levels, "level_stats": stats, "chunks": [], "by_level": {},
                  "page_text": "", "page_start": None}
    else:
        end = next((offset for page, offset in sorted(stream.page_starts.items()) if page > req.page), len(stream.text))
        visible = [u for u in units if u.char_start < end and u.char_end > start]
        by_level = {name: [u for u in visible if u.level == name] for name in levels}
        result = {"stats": chunk_stats(leaf), "levels": levels, "level_stats": stats, "chunks": by_level[levels[-1]],
                  "by_level": by_level, "page_text": stream.text[start:end], "page_start": start, "page_end": end}
    if request is not None:
        with pymupdf.open(path) as pdf:
            image = "data:image/png;base64," + base64.b64encode(pdf_page_png(pdf, req.page)).decode("ascii")
        inputs = {"filename": req.filename, "page": req.page, "parse": cfg.parse.model_dump(),
                  "chunking": cfg.chunking.model_dump()}
        result["history_id"] = lab_history.save("chunking", current_owner(request), f"{req.filename} · PDF {req.page}쪽",
                                               inputs, {**result, "image": image})
    return result


class EmbeddingPreview(BaseModel):
    texts: list[Annotated[str, Field(min_length=1, max_length=4000)]] = Field(min_length=1, max_length=32)
    embed: EmbedConfig
    query: str | None = Field(default=None, min_length=1, max_length=4000)


@web.post("/labs/embedding")
def preview_embeddings(req: EmbeddingPreview, key: OpenAIKey, request: Request = None) -> dict:
    embed = get_embedder(req.embed, openai_api_key=key)
    vectors = embed.embed_passages(req.texts)
    result = {"model": embed.name, "dim": embed.dim, "vectors": vectors.tolist(),
              "similarity": cosine_similarity_matrix(vectors, vectors).tolist()}
    if req.query:
        result["query_similarity"] = cosine_similarity_matrix(embed.embed_query(req.query)[None, :], vectors)[0].tolist()
    if request is not None:
        label = req.query or f"{embed.name} · 텍스트 {len(req.texts)}개"
        result["history_id"] = lab_history.save("embedding", current_owner(request), label, req.model_dump(), result)
    return result
