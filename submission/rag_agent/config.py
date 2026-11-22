"""프로젝트 전체에서 같이 쓰는 고정값 (Portal 공지 529·621 기준)."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
INDEX_DIR = PROJECT_ROOT / "index"

load_dotenv(PROJECT_ROOT / ".env")

# LLM·임베딩 (.env 에서 읽음. 키 값은 코드·로그에 절대 남기지 않는다)
# 11/23 09:00부터 공식 평가 모델: 생성 gpt-6-luna, 임베딩 text-embedding-3-small (Portal 공지)
GENERATION_MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")
EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
LLM_TIMEOUT_SEC = 25.0

# 검색 구성: vector(A) / hybrid(B) / rerank(C). 실험할 때는 .env 나 환경변수로 바꾼다.
RETRIEVAL_MODE = os.getenv("RETRIEVAL_MODE", "hybrid")
CONTEXT_K = int(os.getenv("CONTEXT_K", "8"))  # 답변 생성에 넣는 조각 수
RERANK_CANDIDATES = int(os.getenv("RERANK_CANDIDATES", "20"))  # 재정렬할 후보 수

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
