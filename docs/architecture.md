# 시스템 아키텍처

## 1. 계층 구조

| 계층 | 위치 | 설계 원칙 |
|---|---|---|
| **RAG Core** | `app/core/*` | UI나 DB를 모르는 순수 함수 계층입니다. 입출력은 `app/schemas/models.py` 모델을 사용합니다. |
| **Pipeline** | `app/pipeline/` | Core 모듈을 순서대로 호출하고 각 단계의 입출력·설정을 `Tracer.stage()`로 기록합니다. |
| **Experiment** | `app/experiments/runner.py`, `app/evaluation/` | 설정과 데이터셋 조합으로 여러 Run을 실행하고 평가 지표를 계산합니다. |
| **Storage** | `app/storage/` | SQLite(WAL 모드)로 메타데이터와 산출물을 저장하고, Qdrant로 벡터 검색을 수행합니다. |
| **Worker** | `app/workers/worker.py` | 팀 작업은 `jobs`, 단계별 RAG 작업은 `rag_work_jobs`에 등록하고 SQLite에서 선점해 실행합니다. |
| **API** | `app/api/main.py`, `app/api/routes/` | FastAPI 앱을 구성하고 자원별 라우터를 `/api`에 연결합니다. |
| **Web** | `frontend/`, `web/` | React 화면과 공통 컴포넌트는 `frontend/`에 있습니다. FastAPI가 `web/`의 번들과 스타일을 제공합니다. |

웹 UI를 통하지 않고도 `scripts/ask.py`, `scripts/build_index.py`, `scripts/run_experiment.py` 스크립트를 통해 동일한 파이프라인을 실행할 수 있습니다.

## 2. 데이터 흐름

### 오프라인 인덱싱 (`pipeline/offline.py: build_index`)

1. **`pdf_parsing`**: PyMuPDF로 텍스트 블록을 추출합니다. 첫 블록(`Home > …`)은 breadcrumb으로 분리하고, 마지막 블록의 인쇄 페이지 라벨은 제거합니다. 이후 목차(TOC)를 기준으로 각 페이지에 섹션 경로를 매핑합니다.
2. **`chunking`**: 문서 전체를 하나의 텍스트 스트림과 세그먼트(페이지, 섹션, 모델 범위)로 구성한 뒤 오프셋 기준으로 자릅니다. 덕분에 어떤 청킹 방식을 쓰더라도 청크에서 원문 위치와 페이지를 정확히 역추적할 수 있습니다.
3. **`embedding`**: 섹션 경로와 본문을 합친 `search_text`를 임베딩합니다. NumPy 직접 비교와 Qdrant 복원에 사용할 벡터를 SQLite에 저장합니다.
4. **`vector_indexing`**: Qdrant에 `chunks_<index_version>` 컬렉션을 생성합니다. 현재 Qdrant 저장소에 컬렉션이 없는 인덱스는 SQLite에 저장된 벡터로 복원하며, 업로드가 완료되면 같은 이름의 별칭(alias)으로 공개합니다.

### 온라인 질의응답 (`pipeline/online.py: run_query`)

`query_processing` → (`query_embedding` → `dense_retrieval`) / `bm25_retrieval` → `rrf_fusion` → `reranking` → `context_assembly` → `prompt_construction` → `llm_generation` → `citation_validation`

## 3. 모델 적용 범위 (`applicable_models`)

매뉴얼 1권에 여러 모델의 내용이 함께 수록되어 있습니다(표지 기준 잉크젯 9종, 레이저 12종). 각 청크에는 다음 기준에 따라 적용 모델 범위를 기록합니다.

| `basis` | 의미 |
|---|---|
| `explicit` | 한 줄 전체가 모델명인 블록 헤더(예: `DCP-T530DW/DCP-T535DW`) 아래에 위치한 경우로, 해당 모델들에만 적용됩니다. |
| `document_default` | 별도 모델 표기가 없는 경우로, 문서 표지에 적힌 전체 모델에 적용된다고 **가정**합니다(가정 사실도 함께 기록). |
| `unknown` | 적용 모델을 판단할 수 없는 경우입니다. |

`(MFC-T930DW/MFC-T935DW) …`처럼 문장 안에 포함된 인라인 조건은 해당 문장에만 적용되므로 청크 단위 범위로 분리하지 않고 본문에 그대로 남겨 LLM이 읽도록 합니다. 질문에서 특정 모델명이 탐지되면 해당 모델이 포함된 청크만 필터링해 검색합니다(`use_model_filter`).

## 4. 저장 구조

메타데이터와 산출물은 SQLite(`artifacts/lab.sqlite3`, WAL 모드)에 저장합니다.

| 용도 | 테이블 | 저장 내용 |
|---|---|---|
| 인덱스 | `index_versions`, `index_build_heads` | 파싱·청킹·색인 설정, 데이터 버전, 빌드 상태와 Trace, 같은 설정의 최신 버전 |
| 실험 | `experiments`, `eval_results`, `stage_settings` | 실험 설정과 변경 이력, 문항별 평가, 재사용할 단계 설정 |
| 개인 작업 | `rag_work`, `rag_work_outputs`, `work_traces`, `lab_runs` | 단계별 RAG 작업과 결과, 작업 소유 Trace, 분석 화면의 실행 기록 |
| MCP | `rag_mcp_snapshots`, `rag_mcp_clients`, `rag_mcp_credentials` | 고정한 작업 결과, 등록된 클라이언트, 연결 자격 증명 |
| 실행과 산출물 | `runs`, `stage_traces`, `artifacts` | 개별 질의 결과, 단계 입출력·시간·캐시 기록, JSON·JSONL·NPY 본문 |
| 백그라운드 큐 | `jobs`, `rag_work_jobs` | 팀 인덱스·실험 작업과 개인 단계 실행의 상태 및 진행 상황 |
| 조회 캐시 | `openai_model_catalogs`, `cache_entries` | OpenAI 모델 목록과 파이프라인 단계 결과 |

산출물 키는 기존 상대 경로 형식을 그대로 따릅니다. `parsed/`, `indexes/<iv>/{chunks.jsonl,vectors.npy,manifest.json}`, `runs/<run_id>.json`, `traces/<trace_id>/*.json`(대용량 단계 입출력), `experiments/<id>/results.json` 경로로 조회할 수 있습니다. 기존 파일 산출물은 스키마 마이그레이션에서 SQLite로 가져옵니다. 이전 실행 기록도 동일한 키로 내용을 읽습니다.

데이터 계층 관계는 **Experiment → Run → Stage Trace → Artifact** 순으로 연결됩니다.

## 5. 동시성 및 잠금 처리

- **SQLite WAL + `busy_timeout`**: 여러 프로세스가 동시에 읽을 수 있으며 쓰기 작업만 직렬화됩니다.
- **작업 선점**: `BEGIN IMMEDIATE` 트랜잭션 안에서 `queued` 상태를 `running`으로 전환하므로 Worker가 여러 개여도 중복 실행되지 않습니다(관련 테스트 포함).
- **비정상 종료 복구**: 작업, 실험, 인덱스 빌드는 실행 중 SQLite 옆에 파일 잠금을 유지합니다. Worker가 시작될 때 잠금이 해제된 채로 남아 있는 `running` 작업·실험과 `building` 인덱스만 `failed`로 정리합니다. 개인 단계 실행은 워커가 다시 선점해 현재 단계부터 이어갑니다. 같은 SQLite 파일을 사용하는 프로세스들은 DB 디렉터리를 공유해야 합니다.
- **Qdrant 잠금**: 임베디드 Qdrant는 폴더 단위 잠금을 사용하므로 작업할 때마다 열고 닫도록 구현했습니다. 공용 서버 배포에서는 Qdrant 서버 모드를 사용합니다.

## 6. 의도적으로 제외한 기능

- **임의의 Gold 정답 생성 배제**: 정답 근거가 불명확한 문항에 대해 임의로 Gold 답안을 만들지 않습니다(`smoke` 세트는 TOC 섹션 범위를 기반으로 했으며, 팀 검토 필요 상태로 표시했습니다).
- **답변 정확도 자동 판정 배제**: 최종 답변의 정확도는 실험 화면의 문항별 결과에서 사람이 직접 판정합니다.
- **LLM 단가 하드코딩 배제**: 모델별 단가는 코드에 넣지 않고 팀이 공식 가격표에서 확인한 값을 `configs/pricing.yaml`에 입력해 사용합니다.
