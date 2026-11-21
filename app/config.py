"""설정 관리.

- Settings: 환경변수(.env)에서 읽는 런타임 설정 (경로, API 키, 서버 주소).
- PipelineConfig: 실험 단위 설정 (v2). YAML로 저장/로드하고, 해시로 버전을 식별한다.
  설정값 하나라도 바뀌면 해시가 바뀌므로 "같은 설정 = 같은 해시" 로 재현성을 확인할 수 있다.

v2 설정은 고정 골격 + 칸마다 연산자 목록이다 (app/operators 참고).
    parse → chunking.levels[] → indexes[] → retrieval[] (검색 단계) → post[] → context → generation
예전 v1 설정(chunk / retrieval / rerank 필드)은 읽을 때 자동으로 v2 로 바뀐다.
v1 로 똑같이 표현되는 설정은 해시·인덱스 버전을 v1 방식으로 계산해 예전 실험·인덱스와 그대로 이어진다.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parent.parent
OPENAI_API_BASE_URL = "https://api.openai.com/v1"


def _load_dotenv(path: Path) -> None:
    """의존성 없이 .env 로드 (이미 설정된 환경변수는 덮어쓰지 않음)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if not v.startswith(("'", '"')):
            v = v.split(" #", 1)[0].strip()  # 인라인 주석 제거
        os.environ.setdefault(k.strip(), v.strip('"').strip("'"))


_load_dotenv(ROOT / ".env")


class Settings(BaseModel):
    data_dir: Path = Field(default_factory=lambda: Path(os.getenv("RAG_DATA_DIR", ROOT / "data")))
    artifact_dir: Path = Field(default_factory=lambda: Path(os.getenv("RAG_ARTIFACT_DIR", ROOT / "artifacts")))
    db_path: Path = Field(default_factory=lambda: Path(os.getenv("RAG_DB_PATH", ROOT / "artifacts" / "lab.sqlite3")))
    # QDRANT_URL 이 있으면 서버 모드, 없으면 artifacts/qdrant_local 아래 임베디드 모드
    qdrant_url: str | None = Field(default_factory=lambda: os.getenv("QDRANT_URL") or None)
    qdrant_api_key: str | None = Field(default_factory=lambda: os.getenv("QDRANT_API_KEY") or None)
    openai_api_key: str | None = Field(default_factory=lambda: os.getenv("OPENAI_API_KEY") or None)
    openai_base_url: str = Field(default_factory=lambda: os.getenv("OPENAI_BASE_URL", OPENAI_API_BASE_URL))
    api_url: str = Field(default_factory=lambda: os.getenv("RAG_API_URL", "http://localhost:8000"))
    # 대회 대상 모델 10종 (발제문 기준으로 팀이 채운다. 비어 있으면 문서 전체 모델 사용)
    target_models: list[str] = Field(
        default_factory=lambda: [m.strip() for m in os.getenv("TARGET_MODELS", "").split(",") if m.strip()]
    )

    @property
    def pdf_dir(self) -> Path:
        return self.data_dir / "pdfs"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.artifact_dir.mkdir(parents=True, exist_ok=True)
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    return s


# ---------------------------------------------------------------------------
# 파이프라인 설정
# ---------------------------------------------------------------------------
class ParseConfig(BaseModel):
    # pymupdf: 텍스트 블록 / pdfplumber: 글자 배치 기반 줄 / pymupdf4llm: Markdown(제목·목록 표시)
    parser: Literal["pymupdf", "pdfplumber", "pymupdf4llm"] = "pymupdf"
    extract_tables: bool = False     # 표 추출은 느리므로 기본 off (Parsing Lab에서 페이지 단위로 확인)
    strip_breadcrumb: bool = True    # 페이지 상단 "Home > ..." 경로를 본문에서 분리


class ChunkConfig(BaseModel):
    method: Literal["fixed", "recursive", "section", "page"] = "section"
    chunk_size: int = Field(600, ge=1, le=5000)   # 문자 수 기준
    chunk_overlap: int = Field(100, ge=0)
    separators: list[str] = ["\n\n", "\n", ". ", " ", ""]
    prepend_section_title: bool = True  # 임베딩/검색 텍스트 앞에 섹션 경로를 붙임

    @model_validator(mode="after")
    def _overlap_smaller_than_size(self) -> "ChunkConfig":
        # 청킹 Lab·인덱스 빌드·실험이 모두 같은 기준을 쓰도록 설정 단계에서 막는다
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("청크 겹침(chunk_overlap)은 청크 크기(chunk_size)보다 작아야 합니다")
        return self


OPENAI_EMBEDDING_DIMENSIONS = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
}
OPENAI_FIXED_EMBEDDING_MODEL = "text-embedding-ada-002"
OPENAI_EMBEDDING_BATCH_MAX = 2048
OPENAI_EMBEDDING_REQUEST_TOKENS = 300_000
HASH_EMBEDDING_DIM_MAX = 8192


def validate_openai_embedding(model: str, dim: int | None, batch_size: int) -> None:
    if batch_size > OPENAI_EMBEDDING_BATCH_MAX:
        raise ValueError(f"OpenAI 배치 크기는 1~{OPENAI_EMBEDDING_BATCH_MAX} 사이여야 합니다.")
    maximum = OPENAI_EMBEDDING_DIMENSIONS.get(model)
    if dim is not None and model == OPENAI_FIXED_EMBEDDING_MODEL and dim != maximum:
        raise ValueError(f"{model}의 출력 차원은 {maximum}으로 고정입니다.")
    if dim is not None and maximum is not None and dim > maximum:
        raise ValueError(f"{model}의 차원은 1~{maximum} 사이여야 합니다.")


class EmbedConfig(BaseModel):
    # hash: 의존성 없는 교육/테스트용 (의미 이해 X)
    # sentence_transformers: 로컬 CPU/GPU 모델
    # openai: OpenAI Embeddings API
    provider: Literal["hash", "sentence_transformers", "openai"] = "sentence_transformers"
    model: str = "intfloat/multilingual-e5-small"
    dim: int | None = Field(None, ge=1)  # hash 전용 / openai dimensions 파라미터
    query_prefix: str = "query: "    # e5 계열은 query:/passage: 접두어가 필요
    passage_prefix: str = "passage: "
    batch_size: int = Field(32, ge=1)
    normalize: bool = True

    @model_validator(mode="after")
    def _embedding_limits(self) -> "EmbedConfig":
        if self.provider == "openai":
            validate_openai_embedding(self.model, self.dim, self.batch_size)
        if self.provider == "hash" and self.dim is not None and self.dim > HASH_EMBEDDING_DIM_MAX:
            raise ValueError(f"해시 차원은 1~{HASH_EMBEDDING_DIM_MAX} 사이여야 합니다.")
        return self


class RetrievalConfig(BaseModel):
    method: Literal["dense", "bm25", "hybrid"] = "dense"
    top_k: int = Field(10, ge=1, le=100)
    use_model_filter: bool = True    # 질문에서 모델명이 탐지되면 해당 모델에 적용되는 청크만 검색
    exact_search: bool = False       # Qdrant exact(brute-force) vs HNSW
    bm25_k1: float = Field(1.5, ge=0, le=10)
    bm25_b: float = Field(0.75, ge=0, le=1)
    bm25_tokenizer: Literal["kiwi", "whitespace", "char_bigram"] = "kiwi"
    bm25_idf: Literal["lucene", "okapi"] = "lucene"
    candidate_k: int = Field(30, ge=1, le=500)   # hybrid 에서 각 검색기가 가져오는 후보 수
    rrf_k: int = Field(60, ge=1, le=1000)
    dense_weight: float = Field(1.0, ge=0, le=10)
    bm25_weight: float = Field(1.0, ge=0, le=10)


class RerankConfig(BaseModel):
    enabled: bool = False
    model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"  # GPU 서버면 BAAI/bge-reranker-v2-m3
    candidate_k: int = Field(20, ge=1, le=200)


class ContextConfig(BaseModel):
    top_k: int = Field(5, ge=1, le=50)
    max_tokens: int = Field(3000, ge=1, le=100000)
    order: Literal["relevance", "document"] = "relevance"
    dedupe: bool = True


class GenerationConfig(BaseModel):
    provider: Literal["openai", "mock"] = "openai"
    model: str = Field(default_factory=lambda: os.getenv("OPENAI_MODEL", ""))
    prompt_version: str = "v1"
    mode: Literal["llm_only", "rag", "gold_context"] = "rag"
    temperature: float | None = Field(0.0, ge=0, le=2)  # None = 요청에 포함하지 않음 (모델 기본값)
    max_output_tokens: int = Field(800, ge=1, le=32000)

    @field_validator("model", mode="before")
    @classmethod
    def _model_from_env(cls, v: str | None) -> str:
        # 빈 값이면 환경변수에서 채운다 → 실제 사용한 모델명이 설정/해시에 기록됨
        return v or os.getenv("OPENAI_MODEL", "")


CacheMode = Literal["read_write", "read", "write", "bypass"]


class CacheConfig(BaseModel):
    """단계별 캐시 정책.

    결과를 바꾸지 않는 '실행 정책'이므로 config_hash·index_version 계산에서 뺀다
    (캐시를 끄고 켜도 같은 파이프라인으로 비교된다).
      read_write : 있으면 재사용하고, 없으면 계산해 저장 (기본)
      read       : 있으면 재사용, 새로 계산한 결과는 저장하지 않음
      write      : 항상 새로 계산하고 결과로 캐시를 덮어씀
      bypass     : 캐시를 읽지도 쓰지도 않음 (순수 실행 시간 측정용)
    enabled=False 이면 모든 단계가 bypass 다.
    """
    enabled: bool = True
    pdf_parsing: CacheMode = "read_write"      # (PDF SHA256, ParseConfig)
    embedding: CacheMode = "read_write"        # (청크 텍스트, EmbedConfig) — 텍스트마다
    index: CacheMode = "read_write"            # 같은 index_version 재사용. write/bypass 면 다시 빌드
    query_embedding: CacheMode = "read_write"  # (질문, EmbedConfig)
    retrieval: CacheMode = "read_write"        # (검색기·융합 연산자와 파라미터, 질문, index_version, 범위·필터)
    reranking: CacheMode = "read_write"        # (재정렬 연산자와 파라미터, 질문, 후보 목록)
    llm_generation: CacheMode = "read_write"   # (프롬프트 메시지, 공급자·모델, temperature, max_output_tokens)
    summary: CacheMode = "read_write"          # 인덱스 표현용 LLM 요약 (청크 본문, 지시문, 모델)

    def mode_for(self, stage: str) -> str:
        return getattr(self, stage) if self.enabled else "bypass"


class LegacyPipelineConfig(BaseModel):
    """v1 설정 형식 (읽기 호환·예전 해시 계산용)."""
    name: str = "baseline"
    parse: ParseConfig = ParseConfig()
    chunk: ChunkConfig = ChunkConfig()
    embed: EmbedConfig = EmbedConfig()
    retrieval: RetrievalConfig = RetrievalConfig()
    rerank: RerankConfig = RerankConfig()
    context: ContextConfig = ContextConfig()
    generation: GenerationConfig = GenerationConfig()
    cache: CacheConfig = CacheConfig()  # 실행 정책 — 아래 해시들에 포함하지 않는다

    # --- 버전 식별 -------------------------------------------------------
    def index_key(self) -> dict[str, Any]:
        """인덱스를 결정하는 설정만 (parse + chunk + embed). 이 값이 같으면 인덱스 재사용."""
        return {"parse": self.parse.model_dump(), "chunk": self.chunk.model_dump(), "embed": self.embed.model_dump()}

    def config_hash(self) -> str:
        # cache 는 결과가 아닌 실행 방식이므로 제외한다 (캐시 on/off 가 파이프라인 동일성을 깨지 않게)
        return stable_hash(self.model_dump(exclude={"name", "cache"}))


# ---------------------------------------------------------------------------
# v2: 고정 골격 + 칸마다 연산자
# ---------------------------------------------------------------------------
NAME_PATTERN = r"^[a-z][a-z0-9_]{0,23}$"
RunMode = Literal["rag", "llm_only", "gold_context"]


class Step(BaseModel):
    """칸 하나에 들어가는 연산자 한 개. params 는 연산자의 Params 로 검사·기본값 채움."""
    model_config = ConfigDict(extra="forbid")
    op: str
    params: dict[str, Any] = {}


class ChunkLevel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("chunk", pattern=NAME_PATTERN, description="계층 이름 (예: parent, child)")
    within: str | None = Field(None, description="이 계층을 어느 계층 안에서 자를지 (부모 계층 이름). 없으면 문서 전체")
    steps: list[Step] = Field(min_length=1)


class ChunkingSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skip_front_matter: bool = Field(True, description="표지·목차 쪽을 청킹에서 뺍니다")
    levels: list[ChunkLevel] = Field(min_length=1)


class IndexSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("chunk", pattern=NAME_PATTERN)
    level: str = "chunk"
    represent: Step = Step(op="text")
    embedder: Step | None = Field(None, description="임베딩 연산자. 없으면 BM25 전용 인덱스")


class RetrievalStage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("search", pattern=NAME_PATTERN)
    retrievers: list[Step] = Field(min_length=1)
    fuse: Step | None = None
    top_k: int = Field(10, ge=1, le=500)
    scope: str | None = Field(None, description="앞 검색 단계 이름. 그 결과(또는 그 부모·자식) 안에서만 찾습니다")
    use_model_filter: bool = True


class QueryEmbeddingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    use_model_prefix: bool = Field(True, title="모델 기본 접두어 사용", description="E5 등 모델의 질문 접두어를 사용합니다.")
    prefix: str = Field("", max_length=1000, title="추가 접두어")
    suffix: str = Field("", max_length=1000, title="접미어")


# 고정 골격: 칸 이름 → (연산자 칸, 하나/목록). 순서가 곧 파이프라인 단계 순서다.
SKELETON: list[tuple[str, str, str]] = [
    ("parse", "parse", "one"), ("chunking", "chunk", "levels"), ("indexes", "represent+embed", "indexes"),
    ("query", "query", "list"), ("retrieval", "retrieve+fuse", "stages"), ("post", "post", "list"),
    ("context", "context", "one"), ("prompt", "prompt", "one"), ("generation", "generate", "one"),
    ("validation", "validate", "list"),
]


def _default(key: str) -> Any:
    return _DEFAULT_V2()[key]


class PipelineConfig(BaseModel):
    """실험 단위 설정 (v2). 단계 순서는 고정, 각 단계의 기법은 연산자로 고른다."""
    version: Literal[2] = 2
    name: str = "baseline"
    mode: RunMode = Field("rag", description="rag = 검색한 문맥으로 / llm_only = 검색 없이 / gold_context = 지정한 쪽으로")
    parse: Step = Field(default_factory=lambda: Step.model_validate(_default("parse")))
    chunking: ChunkingSpec = Field(default_factory=lambda: ChunkingSpec.model_validate(_default("chunking")))
    indexes: list[IndexSpec] = Field(default_factory=lambda: [IndexSpec.model_validate(x) for x in _default("indexes")],
                                     min_length=1)
    query: list[Step] = Field(default_factory=lambda: [Step.model_validate(x) for x in _default("query")])
    query_embedding: QueryEmbeddingConfig | None = Field(None, exclude_if=lambda value: value is None)
    retrieval: list[RetrievalStage] = Field(
        default_factory=lambda: [RetrievalStage.model_validate(x) for x in _default("retrieval")], min_length=1)
    post: list[Step] = []
    context: Step = Field(default_factory=lambda: Step.model_validate(_default("context")))
    prompt: Step = Field(default_factory=lambda: Step.model_validate(_default("prompt")))
    generation: Step = Field(default_factory=lambda: Step.model_validate(_default("generation")))
    validation: list[Step] = Field(default_factory=lambda: [Step.model_validate(x) for x in _default("validation")])
    cache: CacheConfig = CacheConfig()  # 실행 정책 — 해시에 포함하지 않는다

    @model_validator(mode="before")
    @classmethod
    def _upgrade_v1(cls, data: Any) -> Any:
        if isinstance(data, dict) and is_v1(data):
            return v1_to_v2(data)
        return data

    @model_validator(mode="after")
    def _check(self) -> "PipelineConfig":
        check_pipeline(self)
        return self

    # --- 구조 조회 -------------------------------------------------------
    def level(self, name: str) -> ChunkLevel:
        return next(lv for lv in self.chunking.levels if lv.name == name)

    def index(self, name: str) -> IndexSpec:
        return next(ix for ix in self.indexes if ix.name == name)

    def ancestors(self, level: str) -> list[str]:
        return level_ancestors(self.chunking, level)

    def stage_level(self, stage: RetrievalStage) -> str:
        return self.index(stage.retrievers[0].params["index"]).level

    # --- 버전 식별 -------------------------------------------------------
    def legacy(self) -> LegacyPipelineConfig | None:
        """v1 로 똑같이 표현되면 그 v1 설정 (예전 해시·인덱스와 잇기 위해)."""
        return to_legacy(self)

    def legacy_index(self) -> LegacyPipelineConfig | None:
        """인덱스 부분(파싱·청킹·인덱스)만 v1 로 똑같이 표현되면, 그 부분을 담은 v1 설정."""
        return legacy_index_of(self)

    def index_part(self) -> dict[str, Any]:
        return {"parse": self.parse.model_dump(), "chunking": self.chunking.model_dump(),
                "indexes": [ix.model_dump() for ix in self.indexes]}

    def index_key(self) -> dict[str, Any]:
        """인덱스를 결정하는 설정만 (파싱 + 청킹 계층 + 인덱스 표현·임베딩). 같으면 인덱스 재사용."""
        old = self.legacy_index()
        if old is not None:  # v1 과 같은 인덱스 → 예전 index_version 그대로
            return old.index_key()
        return self.index_part()

    def config_hash(self) -> str:
        # cache 는 결과가 아닌 실행 방식이므로 제외한다 (캐시 on/off 가 파이프라인 동일성을 깨지 않게)
        legacy = self.legacy()
        if legacy is not None:
            return legacy.config_hash()
        return stable_hash(self.model_dump(exclude={"name", "cache"}))

    @classmethod
    def from_yaml(cls, path: str | Path) -> "PipelineConfig":
        return cls.from_yaml_str(Path(path).read_text(encoding="utf-8"))

    @classmethod
    def from_yaml_str(cls, text: str) -> "PipelineConfig":
        return cls.model_validate(yaml.safe_load(text) or {})

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.model_dump(), allow_unicode=True, sort_keys=False)


def level_ancestors(chunking: "ChunkingSpec", level: str) -> list[str]:
    by = {lv.name: lv for lv in chunking.levels}
    out, cur = [], by[level].within
    while cur:
        out.append(cur)
        cur = by[cur].within
    return out


def stable_hash(obj: Any, n: int = 12) -> str:
    blob = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:n]


def index_version_id(cfg: PipelineConfig, dataset_version: str) -> str:
    return f"idx_{stable_hash({'cfg': cfg.index_key(), 'data': dataset_version}, 10)}"


@lru_cache
def git_commit_sha() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# v1 ↔ v2 변환과 구조 검사
# ---------------------------------------------------------------------------
V1_KEYS = {"chunk", "rerank", "embed"}


def is_v1(data: dict[str, Any]) -> bool:
    if data.get("version") == 2:
        return False
    if V1_KEYS & set(data) or isinstance(data.get("retrieval"), dict):
        return True
    for key in ("generation", "context", "parse"):
        if isinstance(data.get(key), dict) and "op" not in data[key]:
            return True
    return False


EMBED_FIELDS = {
    "sentence_transformers": ("model", "query_prefix", "passage_prefix", "batch_size", "normalize"),
    "openai": ("model", "dim", "batch_size", "normalize"),
    "hash": ("model", "dim", "normalize"),
}


def embed_step(e: EmbedConfig) -> dict[str, Any]:
    return {"op": e.provider, "params": {k: getattr(e, k) for k in EMBED_FIELDS[e.provider]}}


def parse_step(p: ParseConfig) -> dict[str, Any]:
    return {"op": p.parser, "params": {"extract_tables": p.extract_tables, "strip_breadcrumb": p.strip_breadcrumb}}


def _chunk_steps(c: ChunkConfig) -> list[dict[str, Any]]:
    size = {"size": c.chunk_size, "overlap": c.chunk_overlap, "unit": "chars"}
    rec = {"op": "recursive", "params": {**size, "separators": list(c.separators), "regex": False}}
    return {
        "fixed": [{"op": "fixed", "params": size}],
        "recursive": [rec],
        "section": [{"op": "split_sections", "params": {"level": 0}}, {"op": "split_model_blocks", "params": {}}, rec],
        "page": [{"op": "split_pages", "params": {}}, rec],
    }[c.method]


def _index_v2(v1: LegacyPipelineConfig) -> dict[str, Any]:
    c = v1.chunk
    return {"parse": parse_step(v1.parse),
            "chunking": {"skip_front_matter": True, "levels": [{"name": "chunk", "within": None, "steps": _chunk_steps(c)}]},
            "indexes": [{"name": "chunk", "level": "chunk", "embedder": embed_step(v1.embed),
                         "represent": {"op": "text", "params": {"section_path": c.prepend_section_title}}}]}


def v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    """v1 설정(dict) → v2 dict. 값 검사는 v1 모델이 먼저 한다 (잘못된 v1 값은 여기서 오류)."""
    v1 = LegacyPipelineConfig.model_validate({k: v for k, v in data.items() if k != "cache"})
    r, rr, g = v1.retrieval, v1.rerank, v1.generation
    first_k = max(r.top_k, rr.candidate_k if rr.enabled else 0)
    dense = {"op": "dense", "params": {"index": "chunk", "exact": r.exact_search, "weight": r.dense_weight}}
    bm25 = {"op": "bm25", "params": {"index": "chunk", "k1": r.bm25_k1, "b": r.bm25_b, "tokenizer": r.bm25_tokenizer,
                                     "idf": r.bm25_idf, "weight": r.bm25_weight}}
    fuse = None
    if r.method == "dense":
        retrievers = [dense]
    elif r.method == "bm25":
        retrievers = [bm25]
    else:
        n = max(r.candidate_k, first_k)
        dense["params"]["top_k"] = bm25["params"]["top_k"] = n
        retrievers = [dense, bm25]
        fuse = {"op": "rrf", "params": {"k": r.rrf_k}}
    out = {
        "version": 2, "name": v1.name, "mode": g.mode, **_index_v2(v1),
        "query": [{"op": "normalize", "params": {}}, {"op": "detect_models", "params": {}}],
        "retrieval": [{"name": "search", "retrievers": retrievers, "fuse": fuse, "top_k": first_k, "scope": None,
                       "use_model_filter": r.use_model_filter}],
        "post": [{"op": "rerank", "params": {"model": rr.model, "top_k": r.top_k}}] if rr.enabled else [],
        "context": {"op": "budget", "params": v1.context.model_dump()},
        "prompt": {"op": "manual_qa", "params": {"version": g.prompt_version}},
        "generation": {"op": g.provider, "params": {"model": g.model, "temperature": g.temperature,
                                                    "max_output_tokens": g.max_output_tokens}},
        "validation": [{"op": "citations", "params": {}}],
    }
    if isinstance(data.get("cache"), dict):
        out["cache"] = data["cache"]
    return out


@lru_cache(maxsize=1)
def _default_v2_cached() -> str:
    return json.dumps(v1_to_v2({}))


def _DEFAULT_V2() -> dict[str, Any]:  # noqa: N802
    return json.loads(_default_v2_cached())


def _norm(dump: Any) -> str:
    return json.dumps(dump, sort_keys=True, ensure_ascii=False, default=str)


def _guess_v1_index(cfg: "PipelineConfig") -> dict[str, Any] | None:
    """인덱스 부분을 v1 값으로 추정 (맞는지는 왕복 변환으로 확인)."""
    if len(cfg.chunking.levels) != 1 or len(cfg.indexes) != 1 or not cfg.chunking.skip_front_matter:
        return None
    ix = cfg.indexes[0]
    if ix.represent.op != "text" or ix.embedder is None or ix.embedder.op not in EMBED_FIELDS \
            or cfg.parse.op not in ("pymupdf", "pdfplumber", "pymupdf4llm"):
        return None
    steps = cfg.chunking.levels[0].steps
    method = {("fixed",): "fixed", ("recursive",): "recursive", ("split_pages", "recursive"): "page",
              ("split_sections", "split_model_blocks", "recursive"): "section"}.get(tuple(s.op for s in steps))
    if method is None:
        return None
    p = steps[-1].params
    chunk = {"method": method, "chunk_size": p.get("size"), "chunk_overlap": p.get("overlap"),
             "prepend_section_title": bool(ix.represent.params.get("section_path", True))}
    if "separators" in p:
        chunk["separators"] = p["separators"]
    embed = {"provider": ix.embedder.op, **{k: v for k, v in ix.embedder.params.items() if k in EmbedConfig.model_fields}}
    return {"parse": {"parser": cfg.parse.op, **cfg.parse.params}, "chunk": chunk, "embed": embed}


def legacy_index_of(cfg: "PipelineConfig") -> LegacyPipelineConfig | None:
    guess = _guess_v1_index(cfg)
    if guess is None:
        return None
    try:
        legacy = LegacyPipelineConfig.model_validate(guess)
        back = PipelineConfig.model_validate(v1_to_v2(legacy.model_dump()))
    except ValueError:
        return None
    return legacy if _norm(back.index_part()) == _norm(cfg.index_part()) else None


def to_legacy(cfg: "PipelineConfig") -> LegacyPipelineConfig | None:
    guess = _guess_v1_index(cfg)
    if guess is None or len(cfg.retrieval) != 1:
        return None
    st = cfg.retrieval[0]
    if st.scope is not None or len(cfg.post) > 1 or (cfg.post and cfg.post[0].op != "rerank") \
            or cfg.context.op != "budget" or cfg.prompt.op != "manual_qa" or cfg.generation.op not in ("openai", "mock"):
        return None
    method = {("dense",): "dense", ("bm25",): "bm25", ("dense", "bm25"): "hybrid"}.get(tuple(r.op for r in st.retrievers))
    if method is None:
        return None
    by = {r.op: r.params for r in st.retrievers}
    d, b = by.get("dense", {}), by.get("bm25", {})
    rerank = cfg.post[0].params if cfg.post else None
    top_k = rerank["top_k"] if rerank and rerank.get("top_k") else st.top_k
    rr_cand = 20
    if rerank:
        rr_cand = st.top_k if st.top_k > top_k else (20 if 20 <= top_k else st.top_k)
    cand = 30
    if method == "hybrid":
        n = d.get("top_k") or st.top_k
        cand = n if n > st.top_k else (30 if 30 <= st.top_k else n)
    dflt = RetrievalConfig()
    guess.update({
        "name": cfg.name,
        "retrieval": {"method": method, "top_k": top_k, "use_model_filter": st.use_model_filter,
                      "exact_search": d.get("exact", dflt.exact_search), "bm25_k1": b.get("k1", dflt.bm25_k1),
                      "bm25_b": b.get("b", dflt.bm25_b), "bm25_tokenizer": b.get("tokenizer", dflt.bm25_tokenizer),
                      "bm25_idf": b.get("idf", dflt.bm25_idf), "candidate_k": cand,
                      "rrf_k": st.fuse.params.get("k", dflt.rrf_k) if st.fuse else dflt.rrf_k,
                      "dense_weight": d.get("weight", 1.0), "bm25_weight": b.get("weight", 1.0)},
        "rerank": {"enabled": bool(rerank), "model": rerank["model"] if rerank else RerankConfig().model,
                   "candidate_k": rr_cand},
        "context": cfg.context.params,
        "generation": {"provider": cfg.generation.op, "mode": cfg.mode, "prompt_version": cfg.prompt.params.get("version"),
                       **cfg.generation.params},
    })
    try:
        legacy = LegacyPipelineConfig.model_validate(guess)
        back = PipelineConfig.model_validate(v1_to_v2(legacy.model_dump()))
    except ValueError:
        return None
    ex = {"name", "cache"}
    return legacy if _norm(back.model_dump(exclude=ex)) == _norm(cfg.model_dump(exclude=ex)) else None


def _err(msg: str) -> None:
    raise ValueError(msg)


def _normalize(slot: str, step: Step, where: str) -> None:
    from app import operators
    try:
        step.params = operators.normalize_params(slot, step.op, step.params)
    except (KeyError, ValueError) as exc:
        _err(f"{where}: {exc.args[0]}")


def check_pipeline(cfg: "PipelineConfig") -> None:
    """칸끼리 맞물리는지 검사하고 연산자 파라미터를 기본값까지 채운다. 잘못되면 어디가 왜 틀렸는지 알려 준다."""
    _normalize("parse", cfg.parse, "파싱")
    levels: dict[str, ChunkLevel] = {}
    for lv in cfg.chunking.levels:
        if lv.name in levels:
            _err(f"청킹 계층 이름 '{lv.name}' 이 두 번 나옵니다")
        if lv.within is not None and lv.within not in levels:
            _err(f"청킹 계층 '{lv.name}': 안에서 자를 계층 '{lv.within}' 이 앞에 없습니다")
        for j, st in enumerate(lv.steps, start=1):
            _normalize("chunk", st, f"청킹 계층 '{lv.name}' {j}번째 단계")
        levels[lv.name] = lv
    idx: dict[str, IndexSpec] = {}
    for ix in cfg.indexes:
        if ix.name in idx:
            _err(f"인덱스 이름 '{ix.name}' 이 두 번 나옵니다")
        if ix.level not in levels:
            _err(f"인덱스 '{ix.name}': 청킹 계층 '{ix.level}' 이 없습니다 (있는 계층: {', '.join(levels)})")
        _normalize("represent", ix.represent, f"인덱스 '{ix.name}' 표현")
        if ix.embedder is not None:
            _normalize("embed", ix.embedder, f"인덱스 '{ix.name}' 임베딩")
        idx[ix.name] = ix
    for j, st in enumerate(cfg.query, start=1):
        _normalize("query", st, f"질문 처리 {j}번째")

    def related(a: str, b: str) -> bool:
        return a == b or a in cfg.ancestors(b) or b in cfg.ancestors(a)

    stages: dict[str, str] = {}  # 단계 이름 → 결과 계층
    for st in cfg.retrieval:
        where = f"검색 단계 '{st.name}'"
        if st.name in stages:
            _err(f"검색 단계 이름 '{st.name}' 이 두 번 나옵니다")
        lv_of = set()
        for j, r in enumerate(st.retrievers, start=1):
            _normalize("retrieve", r, f"{where} {j}번째 검색기")
            name = r.params.get("index")
            if name not in idx:
                _err(f"{where} {j}번째 검색기: 인덱스 '{name}' 이 없습니다 (있는 인덱스: {', '.join(idx)})")
            if r.op == "dense" and idx[name].embedder is None:
                _err(f"{where}: 인덱스 '{name}' 은 임베딩이 없어서 벡터 검색을 쓸 수 없습니다 (BM25 를 쓰거나 임베딩을 고르세요)")
            lv_of.add(idx[name].level)
        if len(lv_of) > 1:
            _err(f"{where}: 한 단계의 검색기들은 같은 청킹 계층의 인덱스를 써야 합니다 ({', '.join(sorted(lv_of))})")
        if len(st.retrievers) > 1 and st.fuse is None:
            _err(f"{where}: 검색기가 둘 이상이면 융합 방법을 고르세요 (예: RRF)")
        if st.fuse is not None:
            _normalize("fuse", st.fuse, f"{where} 융합")
        level = lv_of.pop()
        if st.scope is not None:
            if st.scope not in stages:
                _err(f"{where}: 범위로 쓸 단계 '{st.scope}' 이 앞에 없습니다")
            if not related(stages[st.scope], level):
                _err(f"{where}: '{st.scope}' 결과 계층({stages[st.scope]})과 이 단계 계층({level})이 부모·자식 관계가 아닙니다")
        stages[st.name] = level

    current: str | None = stages[cfg.retrieval[-1].name]
    for j, st in enumerate(cfg.post, start=1):
        where = f"후처리 {j}번째"
        _normalize("post", st, where)
        if st.op == "expand_parent":
            if current is None:
                _err(f"{where} 부모로 확장: 앞에서 섹션·이웃 확장을 했으면 부모 계층을 알 수 없습니다")
            target = st.params.get("level") or levels[current].within
            if not target or target not in cfg.ancestors(current):
                _err(f"{where} 부모로 확장: 결과 계층 '{current}' 의 부모 계층이 없습니다"
                     + (f" ('{target}' 은 부모가 아님)" if target else " — 청킹에 부모 계층을 추가하고 'within' 으로 잇으세요"))
            current = target
        elif st.op in ("expand_section", "expand_neighbors"):
            current = None
    _normalize("context", cfg.context, "문맥 구성")
    _normalize("prompt", cfg.prompt, "프롬프트")
    _normalize("generate", cfg.generation, "답변 생성")
    for j, st in enumerate(cfg.validation, start=1):
        _normalize("validate", st, f"검증 {j}번째")
