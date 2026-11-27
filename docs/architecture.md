# 시스템 아키텍처

## 1. 계층 구조

실험은 에이전트가 `python -m lab`으로 실행하고, 결과는 git의 `records/<record_id>/`에 실험 기록으로 남깁니다. 서버는 기록을 읽어 보여 주고, 다시 실행해 재현을 확인하고, 고정한 기록을 제출합니다. 흐름과 기록 형식은 [에이전트 실험 플랫폼](agent-platform.md)에 있습니다.

| 계층 | 위치 | 설계 원칙 |
|---|---|---|
| **RAG Core** | `app/core/*`, `app/operators/*` | UI나 DB를 모르는 순수 함수와 연산자 registry입니다. 입출력은 `app/schemas/models.py` 모델을 사용합니다. |
| **Pipeline** | `app/pipeline/` | 연산자를 순서대로 호출하고 각 단계의 입출력·설정을 `Tracer.stage()`로 기록합니다. SQL 은 쓰지 않고 `app/storage/`의 기록 함수를 부릅니다. |
| **Experiment** | `app/experiments/runner.py`, `app/evaluation/` | 설정과 데이터셋 조합으로 문항마다 파이프라인을 실행하고 평가 지표를 계산합니다. |
| **Records** | `app/records/`, `lab/` | `lab` CLI, 기록 형식·검증, 실험 → 기록 내보내기, git 공유, 서버의 저장소 동기화·조회·비교·재현·고정. |
| **Submission** | `app/submission/` | 고정 기록의 설정·색인·코드를 Portal 평가용으로 잠그고 `POST /agent/invoke`로 답합니다. |
| **Storage** | `app/storage/` | SQLite(WAL 모드)로 메타데이터와 산출물을 저장하고, Qdrant로 벡터 검색을 수행합니다. |
| **Worker** | `app/workers/` | 기록 재현, 제출 색인 준비를 `jobs`에서 선점해 실행하고 5분마다 저장소의 새 기록을 읽습니다. |
| **API** | `app/api/main.py`, `app/api/routes/` | 세션, 기록, 작업, 제출, 개인 키 라우터를 `/api`에 연결합니다. |
| **Web** | `frontend/`, `web/` | 개요·실험 기록·비교·제출·작업·설정 화면. FastAPI가 `web/`의 번들과 스타일을 제공합니다. |

`scripts/ask.py`(질문 하나), `scripts/build_index.py`(색인만)도 같은 파이프라인을 씁니다.

## 2. 데이터 흐름

### 오프라인 인덱싱 (`pipeline/offline.py: build_index`)

1. **`pdf_parsing`**: PyMuPDF로 텍스트 블록을 추출합니다. 첫 블록(`Home > …`)은 breadcrumb으로 분리하고, 마지막 블록의 인쇄 페이지 라벨은 제거합니다. 이후 목차(TOC)를 기준으로 각 페이지에 섹션 경로를 매핑합니다.
2. **`chunking`**: 문서 전체를 하나의 텍스트 스트림과 세그먼트(페이지, 섹션, 모델 범위)로 구성한 뒤 오프셋 기준으로 자릅니다. 덕분에 어떤 청킹 방식을 쓰더라도 청크에서 원문 위치와 페이지를 정확히 역추적할 수 있습니다.
3. **`embedding`**: 섹션 경로와 본문을 합친 `search_text`를 임베딩합니다. NumPy 직접 비교와 Qdrant 복원에 사용할 벡터를 SQLite에 저장합니다.
4. **`vector_indexing`**: Qdrant에 `chunks_<index_version>` 컬렉션을 생성합니다. 현재 Qdrant 저장소에 컬렉션이 없는 인덱스는 SQLite에 저장된 벡터로 복원하며, 업로드가 완료되면 같은 이름의 별칭(alias)으로 공개합니다.

### 온라인 질의응답 (`pipeline/online.py: execute(QueryRequest)`, 짧은 형태 `run_query`)

`query_processing` → (`query_embedding` → `dense_retrieval`) / `bm25_retrieval` → `rrf_fusion` → `reranking` → `context_assembly` → `prompt_construction` → `llm_generation` → `citation_validation`

- 연산자 호출은 `call_op` 하나가 맡습니다. Trace 단계를 열고, 캐시를 확인하고, 칸마다의 입출력 어댑터(`SLOT_IO`)로 결과를 저장·표시한 뒤 `OpResult(value, view, note, cache_hit)`를 돌려줍니다.
- 단계 함수(`run_retriever`, `fuse_results`, `run_post`, `assemble_context`, `build_prompt`, `generate_answer`, `validate_answer`, 오프라인의 `parse_document`)가 단계마다 Trace를 남기고, `lab run`은 이 Trace를 기록의 `stages/<단계>.jsonl`로 내보냅니다.
- 캐시 키에 실행 키·주소 범위를 넣을지는 연산자가 선언한 `provider_scoped`로 정합니다(`app/operators/_scope.py`). 실행기는 연산자 이름을 비교하지 않습니다.
- 실행이 취소되거나(`JobCancelled`) 시간을 넘기면(`DeadlineExceeded`) `runs.status='cancelled'`로 기록한 뒤 예외를 다시 던집니다. 그 밖의 실패는 `status='error'`로 기록하고 결과에 `error`를 남깁니다(`propagate_errors`면 다시 던집니다).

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
테이블·제약·인덱스는 `app/storage/models.py`의 SQLAlchemy ORM 모델에 정의하고 `Base.metadata.create_all()`로 초기화합니다. DB별 파일 잠금으로 API·Worker·CLI의 동시 초기화를 직렬화합니다. `RAG_DB_READONLY=1`이면 스키마를 건드리지 않고 읽기 전용으로 엽니다. `app/storage/db.py`는 읽기 세션과 쓰기 트랜잭션을 관리합니다. 쓰기 트랜잭션 안의 저장소 호출은 같은 Session에 참여해 함께 커밋·롤백됩니다. JSON 열은 ORM이 직렬화합니다. 기존 테이블에 열을 더할 때는 `app/storage/migrations.py`의 작은 추가형 마이그레이션을 씁니다.

조회 실패는 SQLAlchemy의 `NoResultFound`를 사용하고 API 경계에서 HTTP 404로 변환합니다. 프로그래밍 오류인 `KeyError`와는 구분합니다. SQLite 연결 초기화에 필요한 PRAGMA·트랜잭션 시작만 드라이버에서 처리하며, 애플리케이션의 조회·저장·갱신은 ORM 표현식으로 작성합니다.

| 용도 | 테이블 | 저장 내용 |
|---|---|---|
| 실험 기록 | `records`, `record_files`, `record_reproductions`, `record_syncs` | 저장소에서 읽은 기록의 요약·매니페스트, 파일별 해시와 git 객체, 재현 이력, 동기화 결과 |
| 인덱스 | `index_versions`, `index_build_heads` | 파싱·청킹·색인 설정, 데이터 버전, 빌드 상태와 Trace |
| 실행 | `experiments`, `eval_results`, `runs`, `stage_traces`, `artifacts` | `lab run`이 기록으로 내보내기 전의 실험·문항 결과·단계 입출력, JSON·JSONL·NPY 본문 |
| 제출 | `agent_submissions`, `submission_runner_auth` | 잠근 제출(고정 기록, 색인, 배포 커밋)과 Runner 토큰 |
| 백그라운드 큐 | `jobs` | 재현·제출 색인 작업의 상태와 진행 |
| 캐시 | `cache_entries` | 파이프라인 단계 결과 |

`rag_work`, `lab_runs` 등 이전 웹 실험실의 테이블은 `scripts/migrate_to_records.py`가 읽을 수 있도록 모델만 남겨 두었습니다.

기록 파일 내용은 DB가 아니라 저장소의 git 객체(LFS 포함)에 있습니다. 서버는 처음 읽을 때 `artifacts/record_store/blobs/<sha256>`에 캐시합니다.
산출물 키는 상대 경로 형식을 따릅니다. `indexes/<iv>/{chunks.jsonl,vectors.npy,manifest.json}`, `runs/<run_id>.json`, `traces/<trace_id>/*.json`(대용량 단계 입출력).

## 5. 동시성 및 잠금 처리

- **SQLite WAL + `busy_timeout`**: 여러 프로세스가 동시에 읽을 수 있으며 쓰기 작업만 직렬화됩니다.
- **작업 선점**: 작업별 파일 잠금을 획득한 뒤 `UPDATE … RETURNING`으로 실행 가능한 상태를 확인하며 `running`으로 전환합니다. 실행이 끝날 때까지 잠금을 유지하므로 Worker가 여러 개여도 중복 실행되지 않습니다(관련 테스트 포함).
- **비정상 종료 복구**: 작업, 실험, 인덱스 빌드는 실행 중 SQLite 옆에 파일 잠금을 유지합니다. Worker가 시작될 때 잠금이 해제된 채로 남아 있는 작업·실험과 `building` 인덱스를 `failed`로 정리합니다. 결과를 남기지 못한 재현은 기록을 열 때 `failed`(취소면 이전 판정)로 정리합니다. 같은 SQLite 파일을 사용하는 프로세스들은 DB 디렉터리를 공유해야 합니다.
- **저장소 동기화**: 한 번에 하나만 실행합니다(`records/sync` 잠금). 서버는 저장소에 쓰지 않습니다.
- **Qdrant 잠금**: 임베디드 Qdrant는 폴더 단위 잠금을 사용하므로 작업할 때마다 열고 닫도록 구현했습니다. 공용 서버 배포에서는 Qdrant 서버 모드를 사용합니다.

## 6. 의도적으로 제외한 기능

- **임의의 Gold 정답 생성 배제**: 정답 근거가 불명확한 문항에 대해 임의로 Gold 답안을 만들지 않습니다(`smoke` 세트는 TOC 섹션 범위를 기반으로 했으며, 팀 검토 필요 상태로 표시했습니다).
- **답변 정확도 자동 판정 배제**: 최종 답변의 정확도는 사람이 판정하고, 판정 결과도 새 실험 기록으로 남깁니다.
- **LLM 단가 하드코딩 배제**: 모델별 단가는 코드에 넣지 않고 팀이 공식 가격표에서 확인한 값을 `configs/pricing.yaml`에 입력해 사용합니다.
