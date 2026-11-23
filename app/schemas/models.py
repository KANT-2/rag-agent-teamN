"""공통 데이터 모델 (Pydantic).

모든 파이프라인 단계는 이 모델들을 입력/출력 계약으로 사용한다.
UI, API, 스크립트 모두 동일한 모델을 공유하므로 단계 간 데이터 흐름을 추적하기 쉽다.

페이지 번호 규칙
- pdf_page: PDF 파일의 실제 페이지 번호 (1부터 시작). PDF 뷰어에서 "n번째 페이지".
- printed_page: 문서에 인쇄된 페이지 라벨 (예: "35", "iv", "C1"). PDF 페이지와 다를 수 있다.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Offline: 문서 / 페이지 / 청크
# ---------------------------------------------------------------------------
class Document(BaseModel):
    document_id: str                 # 안정적인 ID (파일명 기반)
    source_file: str                 # data/pdfs/ 아래 파일명
    title: str
    page_count: int
    sha256: str                      # 원본 PDF 해시 → 데이터 버전 식별
    document_models: list[str] = []  # 표지에 명시된 전체 지원 모델

# 청크의 적용 모델 근거: 모델 블록 헤더 아래(explicit) / 표지 모델 전체로 가정(document_default) / 모름(unknown)
ModelScopeBasis = Literal["explicit", "document_default", "unknown"]
MODEL_SCOPE_BASES: tuple[str, ...] = ("explicit", "document_default", "unknown")


class TableData(BaseModel):
    bbox: list[float]
    rows: list[list[str | None]]
    markdown: str


class DocumentPage(BaseModel):
    document_id: str
    source_file: str
    pdf_page: int                    # 1-based 실제 PDF 페이지
    printed_page: str                # 인쇄된 페이지 라벨
    breadcrumb: list[str] = []       # "Home > A > B" 를 분해한 경로
    section_title: str = ""          # 페이지가 속한 섹션 제목 (TOC 기준)
    section_path: list[str] = []     # TOC 계층 경로
    text: str                        # 본문 (breadcrumb/페이지번호 꼬리 제거 후)
    raw_text: str                    # 파서가 반환한 원문 그대로
    tables: list[TableData] = []
    models_mentioned: list[str] = [] # 본문에 등장한 모델명 (적용 조건 아님!)
    parse_ms: float = 0.0
    errors: list[str] = []


class ModelScope(BaseModel):
    """청크가 어떤 모델에 적용되는지에 대한 판단과 그 근거."""
    models: list[str] = []
    # explicit: ">> 모델" 블록 또는 "(모델/모델)" 표기로 명시
    # document_default: 명시 없음 → 문서 전체 지원 모델에 적용된다고 '가정'
    # unknown: 판단 불가
    basis: ModelScopeBasis = "unknown"


class Chunk(BaseModel):
    chunk_id: str
    document_id: str
    source_file: str
    pdf_pages: list[int]             # 청크가 걸쳐 있는 PDF 페이지들
    printed_pages: list[str]
    section_title: str
    section_path: list[str] = []
    text: str
    char_start: int                  # 문서 전체 텍스트 기준 시작 오프셋
    char_end: int
    token_count: int
    chunk_index: int
    method: str
    applicable_models: list[str] = []
    model_scope_basis: ModelScopeBasis = "unknown"
    vector_row: int | None = None    # 인덱스의 vectors.npy 행 번호(0부터) = Qdrant point id
    # 계층(부모·자식) 계보: 청킹 계층 이름, 부모 청크, 자식 청크들
    level: str = "chunk"
    parent_id: str | None = None
    child_ids: list[str] = []

    @property
    def pdf_page(self) -> int:
        return self.pdf_pages[0]


# ---------------------------------------------------------------------------
# Online: 검색 / 생성
# ---------------------------------------------------------------------------
class SearchQuery(BaseModel):
    raw_question: str
    normalized: str
    detected_models: list[str] = []
    model_filter: list[str] = []     # 실제로 적용한 필터
    top_k: int = 10


class SearchResult(BaseModel):
    chunk_id: str
    document_id: str
    source_file: str
    pdf_page: int
    pdf_pages: list[int] = []
    printed_pages: list[str] = []
    section_title: str
    applicable_models: list[str] = []
    model_scope_basis: ModelScopeBasis = "unknown"
    text: str
    score: float
    rank: int                        # 1-based
    retrieval_method: str            # dense | bm25 | hybrid_rrf | rerank
    details: dict[str, Any] = {}     # 방법별 설명 정보 (BM25 기여도, RRF 순위 등)
    # 출처 추적: 이 결과가 어느 벡터 행·문서 위치에서 왔는지
    vector_row: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    section_path: list[str] = []
    level: str = "chunk"             # 어느 청킹 계층의 단위인지
    index: str | None = None         # 어느 인덱스에서 찾았는지
    parent_id: str | None = None
    expanded_from: list[str] = []    # 확장(부모·섹션·이웃)으로 만들어졌으면 원래 결과 청크들


class RerankResult(BaseModel):
    chunk_id: str
    original_rank: int
    rerank_score: float
    new_rank: int
    rank_change: int                 # 양수 = 순위 상승


class ContextRecord(BaseModel):
    chunk_id: str
    source_file: str
    pdf_pages: list[int]
    printed_pages: list[str]
    section_title: str
    applicable_models: list[str]
    text: str
    token_count: int
    vector_row: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    model_scope_basis: ModelScopeBasis = "unknown"
    level: str = "chunk"
    expanded_from: list[str] = []


class ExcludedChunk(BaseModel):
    chunk_id: str
    reason: str


# 인용 검증 결과. 먼저 걸린 것 하나: 없는 라벨 > 쪽 번호 불일치 > 다른 모델 근거 > 근거 부족 선언 > 인용 없음 > 정상
ValidationStatus = Literal["valid", "invalid_citation", "page_mismatch", "model_mismatch", "insufficient_evidence",
                           "no_citation"]
UNSUPPORTED_STATUSES = ("no_citation", "invalid_citation", "page_mismatch")  # 근거로 뒷받침되지 않은 답변


class Citation(BaseModel):
    chunk_id: str
    source_file: str | None = None
    pdf_page: int | None = None
    printed_page: str | None = None
    exists_in_context: bool = False
    model_applicable: bool | None = None
    notes: list[str] = []


class GenerationResult(BaseModel):
    provider: str
    model: str
    prompt_version: str
    mode: Literal["llm_only", "rag", "gold_context"]
    messages: list[dict[str, str]]
    answer: str
    cited_chunk_ids: list[str] = []
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float | None = None
    raw_response: dict[str, Any] = {}
    cached: bool = False              # LLM 응답을 캐시에서 가져왔으면 True (이번 실행의 비용·지연은 0에 가깝다)


class ValidationReport(BaseModel):
    citations: list[Citation] = []
    has_citations: bool = False
    all_citations_exist: bool = False
    all_models_applicable: bool | None = None
    declared_insufficient: bool = False
    # 답변 본문에 쓴 쪽 번호가 인용한 근거의 쪽과 맞는지 (쪽 번호를 쓰지 않았거나 검사하지 않으면 None)
    pages_match: bool | None = None
    status: ValidationStatus = "no_citation"
    notes: list[str] = []


# ---------------------------------------------------------------------------
# 실험 / 추적 / 평가
# ---------------------------------------------------------------------------
class StageTrace(BaseModel):
    stage_id: str
    trace_id: str
    run_id: str | None = None
    parent_stage_id: str | None = None
    stage_name: str
    stage_type: Literal["offline", "online", "evaluation"]
    input_reference: dict[str, Any] = {}
    output_reference: dict[str, Any] = {}
    config_snapshot: dict[str, Any] = {}
    start_time: datetime
    end_time: datetime | None = None
    duration_ms: float | None = None
    status: Literal["running", "ok", "error"] = "running"
    error_message: str | None = None
    artifacts: list[str] = []


class IndexVersion(BaseModel):
    index_version: str               # 설정 해시 기반 ID
    created_at: datetime = Field(default_factory=utcnow)
    created_by: str = "unknown"
    dataset_version: str             # 원본 PDF 해시 조합
    pipeline: dict[str, Any]         # 인덱스를 결정한 설정 {parse, chunking, indexes}
    chunk_count: int = 0
    embedding_dim: int = 0
    # retired: 예전 형식으로 만들어 더 읽지 않는 인덱스 (같은 설정으로 다시 빌드)
    status: Literal["building", "ready", "failed", "retired"] = "building"
    trace_id: str | None = None
    git_commit_sha: str | None = None


class EvaluationCase(BaseModel):
    question_id: str
    question: str
    target_model: str | None = None
    reference_answer: str | None = None
    gold_source_file: str | None = None
    gold_pdf_pages: list[int] = []   # 페이지 단위 평가 기준
    gold_evidence_span: str | None = None
    answerable: bool = True
    question_category: str | None = None
    origin: Literal["official_dev", "team_made", "smoke"] = "team_made"
    verified_by: str | None = None


class EvaluationResult(BaseModel):
    question_id: str
    run_id: str
    trace_id: str
    retrieved: list[dict[str, Any]] = []   # [{chunk_id, source_file, pdf_pages, rank}]
    first_gold_rank: int | None = None     # 정답 페이지가 처음 등장한 순위
    hit_at: dict[str, bool] = {}
    reciprocal_rank: float = 0.0
    answer: str | None = None
    validation_status: str | None = None
    answer_correct: bool | None = None     # 사람/LLM 판정 (자동 아님)
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    error: str | None = None
