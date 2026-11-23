"""프로젝트 전체에서 같이 쓰는 고정값 (Portal 공지 529·621 기준)."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
INDEX_DIR = PROJECT_ROOT / "index"

load_dotenv(PROJECT_ROOT / ".env")

# Team Agent API 키(Bearer) 파일 — 키 원문이 아니라 해시만 담는다. 파일이 없으면 "인증 없음" (rag_agent/auth.py)
AGENT_KEY_FILE = Path(os.getenv("AGENT_KEY_FILE", str(PROJECT_ROOT / "secrets" / "agent_api_key.json")))

# LLM·임베딩 (.env 에서 읽음. 키 값은 코드·로그에 절대 남기지 않는다)
# 11/23 09:00부터 공식 평가 모델: 생성 gpt-6-luna, 임베딩 text-embedding-3-small (Portal 공지)
GENERATION_MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")
EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
LLM_TIMEOUT_SEC = 25.0

# ── 실험으로 바꿔 볼 수 있는 설정 ──────────────────────────────────────────────
# 바꾸는 법: 환경변수, 또는  python scripts/run_eval.py --set CONTEXT_K=5 --set RETRIEVAL_MODE=rerank
# 실험 기록(runs/)에는 이 값들이 그대로 남는다. 새 설정을 추가할 때는 여기에 한 줄 넣는다.
EXPERIMENT_SETTINGS = {
    "RETRIEVAL_MODE": ("hybrid", "검색 구성: vector(A) / hybrid(B) / rerank(C)"),
    "SEARCH_K": ("20", "검색기(Vector·BM25)마다 가져오는 후보 수"),
    "RRF_K": ("60", "RRF 결합 상수 (클수록 순위 차이를 덜 반영)"),
    "CONTEXT_K": ("8", "답변 생성에 넣는 조각 수"),
    "RERANK_CANDIDATES": ("20", "재정렬할 후보 수 (RETRIEVAL_MODE=rerank 일 때)"),
    "GEN_REASONING_EFFORT": ("low", "gpt-6-luna 추론 강도: low / medium / high"),
    "TABLE_ROW_FILTER": ("off", "on 이면 생성 전에 질문 모델이 없는 표 조건 줄과 그 값 줄을 지움 (EXP-002 A1)"),
    "IGNORE_INSTRUCTION": ("off", "on 이면 '질문 모델이 아닌 괄호의 값은 무시' 지시를 추가 (EXP-002 A2)"),
    # 11/23 EXP-003 결과(연습 세트 추정 84~85 → 93.1)로 기본값 0 → 2 (형준 승인)
    "CROSS_MODEL_K": ("2", "같은 설명서의 다른 모델 전용 조각을 몇 개 덧붙일지 (EXP-003)"),
    "CACHE_MODE": ("off", "on 이면 같은 질문·같은 설정의 답을 저장해 재사용 (EXP-004, 발제문 필수 최적화)"),
}


def _setting(name: str) -> str:
    return os.getenv(name, EXPERIMENT_SETTINGS[name][0])


def current_settings() -> dict:
    """지금 적용된 실험 설정 전체 (실험 기록·/health 에 남긴다)."""
    return {name: _setting(name) for name in EXPERIMENT_SETTINGS}


RETRIEVAL_MODE = _setting("RETRIEVAL_MODE")
SEARCH_K = int(_setting("SEARCH_K"))
RRF_K = int(_setting("RRF_K"))
CONTEXT_K = int(_setting("CONTEXT_K"))
RERANK_CANDIDATES = int(_setting("RERANK_CANDIDATES"))
GEN_REASONING_EFFORT = _setting("GEN_REASONING_EFFORT")
TABLE_ROW_FILTER = _setting("TABLE_ROW_FILTER") == "on"
IGNORE_INSTRUCTION = _setting("IGNORE_INSTRUCTION") == "on"
CROSS_MODEL_K = int(_setting("CROSS_MODEL_K"))
CACHE_MODE = _setting("CACHE_MODE") == "on"
CACHE_DIR = PROJECT_ROOT / "cache"

# 지금 서버가 어떤 단계인지 /health 에 같이 보여 준다 (stub → rag 로 바꿀 예정)
AGENT_MODE = "rag"

INKJET_DOC_ID = "MAN-INKJET-CVT830"
LASER_DOC_ID = "MAN-LASER-CVL2508"
DOCUMENT_IDS = (INKJET_DOC_ID, LASER_DOC_ID)

# PDF 파일 기준 전체 쪽수. evidence 의 pdf_page 가 이 범위를 벗어나면 null 로 보낸다.
PAGE_COUNTS = {INKJET_DOC_ID: 466, LASER_DOC_ID: 633}

# 대상 10개 모델 → 그 모델을 다루는 설명서
TARGET_MODELS = {
    "DCP-T530DW": INKJET_DOC_ID,
    "DCP-T730DW": INKJET_DOC_ID,
    "DCP-T830DW": INKJET_DOC_ID,
    "DCP-T835DW": INKJET_DOC_ID,
    "MFC-T930DW": INKJET_DOC_ID,
    "HL-L2464DW": LASER_DOC_ID,
    "DCP-L2605DW": LASER_DOC_ID,
    "DCP-L2640DW": LASER_DOC_ID,
    "MFC-L2805DW": LASER_DOC_ID,
    "MFC-L2885DW": LASER_DOC_ID,
}

# Runner 제한은 문항당 60초(접속·전송·재시도 포함). 서버 안에서는 여유를 두고 먼저 끊는다.
INVOKE_TIME_BUDGET_SEC = 50.0

# 응답 형식 제한 (공지 621 5번)
MAX_RESPONSE_BYTES = 64 * 1024
MAX_EVIDENCE = 5
MAX_RETRIEVED_IDS = 20
MAX_ANSWER_CHARS = 4000

ABSTAIN_ANSWER = "제공된 설명서에서 해당 정보를 찾을 수 없습니다."
