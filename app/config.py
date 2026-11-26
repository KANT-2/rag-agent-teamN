"""설정 관리.

- Settings: 환경변수(.env)에서 읽는 런타임 설정 (경로, API 키, 서버 주소, 모델 목록의 기본 LLM 모델).
- PipelineConfig: 실험 단위 설정. YAML로 저장/로드하고, 해시로 버전을 식별한다.
  설정값 하나라도 바뀌면 해시가 바뀌므로 "같은 설정 = 같은 해시" 로 재현성을 확인할 수 있다.

파이프라인 설정은 고정 골격 + 칸마다 연산자 목록이다 (app/operators 참고).
    parse → chunking.levels[] → indexes[] → query[] → retrieval[] (검색 단계) → post[] → context → prompt
    → generation → validation[]
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.pipeline.validation import check_pipeline

ROOT = Path(__file__).resolve().parent.parent
OPENAI_API_BASE_URL = "https://api.openai.com/v1"
PRICING_PATH = ROOT / "configs" / "pricing.yaml"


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


# 테스트는 개발자의 .env(로그인·키 설정)에 영향받지 않도록 RAG_SKIP_DOTENV=1 로 끈다 (tests/conftest.py).
if not os.getenv("RAG_SKIP_DOTENV"):
    _load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


class Settings(BaseModel):
    data_dir: Path = Field(default_factory=lambda: Path(os.getenv("RAG_DATA_DIR", ROOT / "data")))
    artifact_dir: Path = Field(default_factory=lambda: Path(os.getenv("RAG_ARTIFACT_DIR", ROOT / "artifacts")))
    db_path: Path = Field(default_factory=lambda: Path(os.getenv("RAG_DB_PATH", ROOT / "artifacts" / "lab.sqlite3")))
    # QDRANT_URL 이 있으면 서버 모드, 없으면 artifacts/qdrant_local 아래 임베디드 모드
    qdrant_url: str | None = Field(default_factory=lambda: _env("QDRANT_URL") or None)
    qdrant_api_key: str | None = Field(default_factory=lambda: _env("QDRANT_API_KEY") or None)
    openai_api_key: str | None = Field(default_factory=lambda: _env("OPENAI_API_KEY") or None)
    openai_base_url: str = Field(default_factory=lambda: _env("OPENAI_BASE_URL", OPENAI_API_BASE_URL))
    openai_model: str = Field(default_factory=lambda: _env("OPENAI_MODEL"))      # 화면 모델 목록의 기본 모델
    openai_model_b: str = Field(default_factory=lambda: _env("OPENAI_MODEL_B"))  # 비교용 두 번째 모델 (선택)
    submission_base_url: str = Field(default_factory=lambda: _env("RAG_SUBMISSION_BASE_URL"))
    # 개인 API 키의 만료 기간
    api_key_ttl_days: int = Field(default_factory=lambda: max(1, int(_env("RAG_API_KEY_TTL_DAYS", "30"))))
    imports_enabled: bool = Field(default_factory=lambda: _env("RAG_IMPORTS_ENABLED", "1").lower() in {"1", "true", "yes"})
    import_max_mb: int = Field(default_factory=lambda: max(1, int(_env("RAG_IMPORT_MAX_MB", "256"))))

    @property
    def pdf_dir(self) -> Path:
        return self.data_dir / "pdfs"

    def openai_endpoint(self, personal_key: str | None) -> tuple[str, str | None]:
        """(주소, 키). 사용자가 넣은 개인 키는 공식 OpenAI 주소로만 보내고, 서버 키는 OPENAI_BASE_URL 로 보낸다."""
        if personal_key:
            return OPENAI_API_BASE_URL, personal_key
        return self.openai_base_url, self.openai_api_key

    def openai_cache_scope(self, personal_key: str | None) -> tuple[str, str]:
        """캐시 키에 넣을 (주소, 키 해시). 다른 키·주소의 응답을 섞어 쓰지 않게 한다."""
        base_url, key = self.openai_endpoint(personal_key)
        return base_url.rstrip("/"), hashlib.sha256((key or "").encode()).hexdigest()


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.artifact_dir.mkdir(parents=True, exist_ok=True)
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    return s


def estimate_llm_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """configs/pricing.yaml:  <model>: {input_per_1m: 0.0, output_per_1m: 0.0}  (USD, 팀이 공식 가격표 확인 후 입력).
    단가가 없으면 None — 단가를 추측하지 않는다."""
    if not PRICING_PATH.exists():
        return None
    price = (yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8")) or {}).get(model)
    if not price:
        return None
    return input_tokens / 1e6 * float(price["input_per_1m"]) + output_tokens / 1e6 * float(price["output_per_1m"])


# ---------------------------------------------------------------------------
# 캐시 정책
# ---------------------------------------------------------------------------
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
    pdf_parsing: CacheMode = "read_write"      # (PDF SHA256, 파싱 연산자·파라미터)
    embedding: CacheMode = "read_write"        # (청크 텍스트, 임베딩 연산자·파라미터) — 텍스트마다
    index: CacheMode = "read_write"            # 최신 성공 버전 재사용. write/bypass 면 새 버전 빌드
    query_embedding: CacheMode = "read_write"  # (질문, 임베딩 연산자·파라미터)
    retrieval: CacheMode = "read_write"        # (검색기·융합 연산자와 파라미터, 질문, index_version, 범위·필터)
    reranking: CacheMode = "read_write"        # (재정렬 연산자와 파라미터, 질문, 후보 목록)
    llm_generation: CacheMode = "read_write"   # (프롬프트 메시지, 공급자·모델, temperature, max_output_tokens)
    summary: CacheMode = "read_write"          # 인덱스 표현용 LLM 요약 (청크 본문, 지시문, 모델)

    def mode_for(self, stage: str) -> CacheMode:
        return getattr(self, stage) if self.enabled else "bypass"


CACHE_STAGES: tuple[str, ...] = tuple(name for name in CacheConfig.model_fields if name != "enabled")


# ---------------------------------------------------------------------------
# 파이프라인: 고정 골격 + 칸마다 연산자
# ---------------------------------------------------------------------------
NAME_PATTERN = r"^[a-z][a-z0-9_]{0,23}$"
RunMode = Literal["rag", "llm_only", "gold_context"]


class Step(BaseModel):
    """칸 하나에 들어가는 연산자 한 개. params 는 연산자의 Params 로 검사·기본값 채움."""
    model_config = ConfigDict(extra="forbid")
    op: str
    params: dict[str, Any] = {}

    @model_validator(mode="after")
    def _store_manual_input(self) -> "Step":
        # 직접 입력(manual) 연산자의 원문은 설정마다 복사되지 않게 한 번만 저장하고 참조(content_ref)만 남긴다.
        # 모든 설정이 Step 을 거치므로 요청·CLI·MCP 어디서 들어와도 저장 전에 바뀐다 (app/storage/input_blobs.py).
        if self.op == "manual" and isinstance(self.params.get("content"), str) and self.params["content"].strip():
            from app.storage import input_blobs

            self.params = input_blobs.externalize({"op": self.op, "params": self.params})["params"]
        return self


def ancestor_levels(parent_of: Mapping[str, str | None], level: str) -> list[str]:
    """{계층: 부모 계층} 표에서 level 의 부모, 조부모, … (가까운 순)."""
    out, cur = [], parent_of.get(level)
    while cur:
        out.append(cur)
        cur = parent_of.get(cur)
    return out


class ChunkLevel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("chunk", pattern=NAME_PATTERN, description="계층 이름 (예: parent, child)")
    within: str | None = Field(None, description="이 계층을 어느 계층 안에서 자를지 (부모 계층 이름). 없으면 문서 전체")
    steps: list[Step] = Field(min_length=1)


class ChunkingSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skip_front_matter: bool = Field(True, description="기존 스트림 정책의 표지·목차 제외 옵션")
    stream: Step | None = Field(None, exclude_if=lambda value: value is None,
                                description="문서·페이지를 청킹 입력으로 만드는 교체 가능한 정책. 생략하면 기존 동작")
    levels: list[ChunkLevel] = Field(min_length=1)

    def ancestors(self, level: str) -> list[str]:
        """level 의 부모, 조부모, … 계층 이름 (가까운 순)."""
        return ancestor_levels({lv.name: lv.within for lv in self.levels}, level)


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


DEFAULT_CHUNK_SIZE = 600
DEFAULT_CHUNK_OVERLAP = 100


def _default_chunking() -> ChunkingSpec:
    """목차 섹션 → 모델 블록 경계로 자른 뒤, 그 안을 문단·문장 단위로 600자 안팎에 맞춘다."""
    return ChunkingSpec(levels=[ChunkLevel(steps=[
        Step(op="split_sections"), Step(op="split_model_blocks"),
        Step(op="recursive", params={"size": DEFAULT_CHUNK_SIZE, "overlap": DEFAULT_CHUNK_OVERLAP}),
    ])])


def _default_indexes() -> list[IndexSpec]:
    return [IndexSpec(embedder=Step(op="sentence_transformers"))]


# 기본 답변 생성 모델. 모델명은 설정에 그대로 적혀 config_hash 에 들어간다 (환경변수로 채우지 않는다).
DEFAULT_GENERATION_MODEL = "gpt-6-luna"


def _default_generation() -> Step:
    return Step(op="openai", params={"model": DEFAULT_GENERATION_MODEL, "retry_without_reasoning": True})


def _default_retrieval() -> list[RetrievalStage]:
    return [RetrievalStage(retrievers=[Step(op="dense", params={"index": "chunk"})])]


class PipelineConfig(BaseModel):
    """실험 단위 설정. 단계 순서는 고정, 각 단계의 기법은 연산자로 고른다."""
    model_config = ConfigDict(extra="forbid")
    name: str = "baseline"
    mode: RunMode = Field("rag", description="rag = 검색한 문맥으로 / llm_only = 검색 없이 / gold_context = 지정한 쪽으로")
    parse: Step = Field(default_factory=lambda: Step(op="pymupdf"))
    chunking: ChunkingSpec = Field(default_factory=_default_chunking)
    indexes: list[IndexSpec] = Field(default_factory=_default_indexes, min_length=1)
    query: list[Step] = Field(default_factory=lambda: [Step(op="normalize"), Step(op="detect_models")])
    query_embedding: QueryEmbeddingConfig | None = Field(None, exclude_if=lambda value: value is None)
    retrieval: list[RetrievalStage] = Field(default_factory=_default_retrieval, min_length=1)
    post: list[Step] = []
    context: Step = Field(default_factory=lambda: Step(op="budget"))
    prompt: Step = Field(default_factory=lambda: Step(op="manual_qa"))
    generation: Step = Field(default_factory=_default_generation)
    validation: list[Step] = Field(default_factory=lambda: [Step(op="citations")])
    cache: CacheConfig = CacheConfig()  # 실행 정책 — 해시에 포함하지 않는다

    @model_validator(mode="after")
    def _check(self) -> "PipelineConfig":
        check_pipeline(self)
        return self

    # --- 구조 조회 -------------------------------------------------------
    def level(self, name: str) -> ChunkLevel:
        return next(lv for lv in self.chunking.levels if lv.name == name)

    def index(self, name: str) -> IndexSpec:
        return next(ix for ix in self.indexes if ix.name == name)

    def stage_level(self, stage: RetrievalStage) -> str:
        return self.index(stage.retrievers[0].params["index"]).level

    # --- 버전 식별 -------------------------------------------------------
    def index_part(self) -> dict[str, Any]:
        """인덱스를 결정하는 설정 (파싱 + 청킹 계층 + 인덱스 표현·임베딩). 같으면 인덱스를 재사용한다."""
        return {"parse": self.parse.model_dump(), "chunking": self.chunking.model_dump(),
                "indexes": [ix.model_dump() for ix in self.indexes]}

    def config_hash(self) -> str:
        # cache 는 결과가 아닌 실행 방식이므로 제외한다 (캐시 on/off 가 파이프라인 동일성을 깨지 않게)
        return stable_hash(self.model_dump(exclude={"name", "cache"}))

    @classmethod
    def from_yaml(cls, path: str | Path) -> "PipelineConfig":
        return cls.from_yaml_str(Path(path).read_text(encoding="utf-8"))

    @classmethod
    def from_yaml_str(cls, text: str) -> "PipelineConfig":
        return cls.model_validate(yaml.safe_load(text) or {})

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.model_dump(), allow_unicode=True, sort_keys=False)


BASELINE_PATH = ROOT / "configs" / "baseline.yaml"


def baseline_config() -> PipelineConfig:
    """팀 기준 설정 (configs/baseline.yaml). 새 작업·실험·화면의 기본값."""
    return PipelineConfig.from_yaml(BASELINE_PATH)


def stable_hash(obj: Any, n: int = 12) -> str:
    blob = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:n]


def index_version_id(cfg: PipelineConfig, dataset_version: str) -> str:
    return f"idx_{stable_hash({'cfg': cfg.index_part(), 'data': dataset_version}, 10)}"


@lru_cache
def git_commit_sha() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return (out.stdout.strip() or None) if out.returncode == 0 else None
