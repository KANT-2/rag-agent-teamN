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


class VisualTableCell(BaseModel):
    row: int = Field(ge=0)
    column: int = Field(ge=0)
    bbox: tuple[float, float, float, float]


class TableData(BaseModel):
    bbox: list[float]
    rows: list[list[str | None]]
    markdown: str
    headers: list[str] = []
    header_external: bool = False
    detection: Literal["ruled", "paired_rules", "aligned_text"] | None = Field(default=None, exclude_if=lambda v: v is None)
    visual_cells: list[VisualTableCell] = Field(default_factory=list, exclude_if=lambda v: not v)


class ContentBlock(BaseModel):
    """자동 추출 또는 외부 PDF 분석으로 만든 의미 단위. text는 검색에 쓰는 원문이다."""
    model_config = {"extra": "forbid"}
    kind: Literal["paragraph", "heading", "table_row", "procedure", "warning", "figure", "error"] = "paragraph"
    text: str = Field(min_length=1)
    bbox: tuple[float, float, float, float] | None = None
    section_path: list[str] | None = None
    applicable_models: list[str] | None = None
    conditions: list[str] = []
    group_id: str | None = None


class ParsingProvenance(BaseModel):
    """Optional import declarations and content fingerprints, not proof of an LLM call.

    Missing model/prompt information stays unset. Artifact references are retained as
    references; importing a page does not open an arbitrary artifact or contact a provider.
    """
    model_config = {"extra": "forbid"}
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$",
                                     exclude_if=lambda value: value is None)
    source_artifact: str | None = Field(default=None, min_length=1, max_length=2048,
                                       exclude_if=lambda value: value is None)
    source_artifact_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$",
                                              exclude_if=lambda value: value is None)
    declared_model: str | None = Field(default=None, min_length=1, max_length=200,
                                      exclude_if=lambda value: value is None)
    declaration_source: Literal["user", "artifact"] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    prompt_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$",
                                     exclude_if=lambda value: value is None)
    parent_content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$",
                                             exclude_if=lambda value: value is None)
    native_text_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$",
                                          exclude_if=lambda value: value is None)
    refined_text_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$",
                                           exclude_if=lambda value: value is None)
    blocks_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$",
                                     exclude_if=lambda value: value is None)


class ParsingWarning(BaseModel):
    """A review signal. It must not discard or replace external page content."""
    code: str
    message: str
    models: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)


PageRole = Literal["body", "cover", "toc", "navigation", "unknown"]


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
    blocks: list[ContentBlock] = []
    # Optional fields are omitted for older pages, preserving their serialized defaults.
    page_role: PageRole | None = Field(default=None, exclude_if=lambda value: value is None)
    parsing_provenance: ParsingProvenance | None = Field(default=None, exclude_if=lambda value: value is None)
    fidelity_warnings: list[ParsingWarning] = Field(default_factory=list, exclude_if=lambda value: not value)
    # External operators own this envelope; the parsing/chunking core does not
    # interpret model-specific restoration or review metadata.
    import_metadata: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)


class TableReference(BaseModel, frozen=True):
    group_id: str
    header: str = ""

    def needs_header(self, text: str) -> bool:
        return bool(self.header) and self.header not in text and not all(
            label + ": " in text for label in self.header.split(" | ") if label)

    def passage(self, text: str) -> str:
        return self.header + "\n" + text if self.needs_header(text) else text


class _TablePassage:
    @property
    def passage(self) -> str:
        return self.table.passage(self.text) if self.table else self.text


class Chunk(BaseModel, _TablePassage):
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
    content_types: list[str] = []
    conditions: list[str] = []
    table: TableReference | None = Field(default=None, exclude_if=lambda v: v is None)

    @property
    def pdf_page(self) -> int:
        return self.pdf_pages[0]

    def provenance(self) -> dict[str, Any]:
        """청크가 어디서 왔는지 (문서 위치·계층·적용 모델). 검색 결과·벡터 행 기록이 같은 필드를 쓴다."""
        return self.model_dump(include=PROVENANCE_FIELDS)


# 청크 → 검색 결과·벡터 행 기록으로 그대로 옮기는 출처 필드
PROVENANCE_FIELDS = frozenset({
    "chunk_id", "document_id", "source_file", "pdf_pages", "printed_pages", "section_title", "section_path",
    "char_start", "char_end", "applicable_models", "model_scope_basis", "level", "parent_id", "table",
})


# ---------------------------------------------------------------------------
# Online: 검색 / 생성
# ---------------------------------------------------------------------------
class SearchQuery(BaseModel):
    raw_question: str
    normalized: str
    detected_models: list[str] = []
    model_filter: list[str] = []     # 실제로 적용한 필터
    top_k: int = 10


class SearchResult(BaseModel, _TablePassage):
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
    table: TableReference | None = Field(default=None, exclude_if=lambda v: v is None)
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


class ContextRecord(BaseModel, _TablePassage):
    chunk_id: str
    source_file: str
    pdf_pages: list[int]
    printed_pages: list[str]
    section_title: str
    applicable_models: list[str]
    text: str
    table: TableReference | None = Field(default=None, exclude_if=lambda v: v is None)
    token_count: int
    vector_row: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    model_scope_basis: ModelScopeBasis = "unknown"
    level: str = "chunk"
    expanded_from: list[str] = []
    # A citation slice keeps the identity of the merged/expanded search context.
    citation_source_chunk_id: str | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def source_chunk_id(self) -> str:
        """The source of this citation, including an unsliced context's own chunk."""
        return self.citation_source_chunk_id or self.chunk_id


class ExcludedChunk(BaseModel):
    chunk_id: str
    reason: str


# 인용 검증 결과. 없는 라벨 > 쪽 불일치 > 다른 모델 > 근거 부족 > 인용 쪽 미확정 > 인용 없음 > 정상
ValidationStatus = Literal["valid", "invalid_citation", "page_mismatch", "model_mismatch", "insufficient_evidence",
                           "no_citation", "ambiguous_page"]
UNSUPPORTED_STATUSES = ("no_citation", "invalid_citation", "page_mismatch")  # 근거로 뒷받침되지 않은 답변


class Citation(BaseModel):
    chunk_id: str
    source_file: str | None = None
    pdf_page: int | None = None
    printed_page: str | None = None
    # A range is preserved when an old context has no verified per-page text bounds.
    # Such a range is never promoted to its first page as an exact citation.
    pdf_pages: list[int] = Field(default_factory=list, exclude_if=lambda value: not value)
    printed_pages: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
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
class IndexVersion(BaseModel):
    index_version: str               # 설정 해시 기반 ID
    created_at: datetime = Field(default_factory=utcnow)
    created_by: str = "unknown"
    dataset_version: str             # 원본 PDF 해시 조합
    pipeline: dict[str, Any]         # 인덱스를 결정한 설정 {parse, chunking, indexes}
    chunk_count: int = 0
    embedding_dim: int = 0
    status: Literal["building", "ready", "failed"] = "building"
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
