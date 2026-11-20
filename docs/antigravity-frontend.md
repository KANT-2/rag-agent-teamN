# Antigravity 프런트엔드 작업 가이드

Brother RAG Research Lab은 Brother 프린터 매뉴얼의 검색과 답변 생성 과정을 연구하는 한국어 웹 작업 공간입니다. 화면 구성과 디자인은 Antigravity가 담당하며, FastAPI가 웹 프런트엔드와 백엔드 API를 동일한 주소에서 제공합니다.

## 초기 설계

첫 화면은 전체 흐름을 한눈에 볼 수 있는 **RAG 파이프라인 그래프**로 구성합니다. PDF 처리, 인덱스, 검색, 답변 생성, 인용 검증 단계를 연결하고, 사용자가 입력한 질문이 선택한 인덱스에서 어떻게 검색되는지 같은 그래프 위에 함께 표시합니다. 각 노드를 열면 해당 단계의 세부 내역을 확인할 수 있습니다. 시안용 예시 데이터에는 최근 실행, 실행 중, 성공, 실패 상태를 모두 포함합니다.

### 주요 화면 구성 및 상호작용

- **그래프 위에서 바로 실행**: 그래프 화면에서 질문, 검색 방식(Dense·BM25·Hybrid), 인덱스, LLM을 즉시 선택할 수 있습니다. 기본으로 최근 실행 결과를 보여주고, 이전 기록을 고르거나 새 질문을 실행할 수 있도록 구성합니다. 새 질문을 실행하면 각 단계가 끝날 때마다 결과와 소요 시간이 실시간으로 표시됩니다.
- **인덱스 빌드 흐름**: 인덱스 버전을 전환하고, 청킹 및 임베딩 설정을 지정해 새 인덱스 빌드를 요청하는 흐름을 제공합니다. 빌드 진행 상태도 그래프에서 바로 확인할 수 있습니다.
- **단계 상세 및 인용 확인**: 단계 상세 패널의 첫 화면에는 **핵심 결과**와 **입력·출력**을 함께 배치하고, 실행 상태·소요 시간·오류 정보는 이어서 확인할 수 있게 합니다. 인용 항목을 선택하면 인용 문단을 상세 패널 상단에 먼저 보여주고, 해당 PDF 페이지 이미지와 추출된 텍스트를 같은 화면에 나란히 띄워 대조할 수 있게 합니다.
- **실행 비교**: 전체 실행 목록에서 두 건을 선택해 나란히 비교할 수 있으며, 각 실행의 질문·인덱스 버전·설정 버전을 명확히 구분해 표시합니다.
- **공유 설정 관리**: 공유 설정은 이름으로 선택하고, 같은 이름 아래에 새 버전을 추가하는 방식으로 관리합니다. 실행 기록에는 당시 사용한 설정 버전을 함께 표시합니다.
- **LLM 선택과 키 관리**: LLM 선택 옵션으로 `Mock`과 `OpenAI`를 제공합니다. 브라우저 세션에 API 키를 입력하면 `OpenAI`를 선택할 수 있고, 키를 입력하기 전에는 `Mock`으로 실행할 수 있습니다.
- **모션 및 접근성**: 애니메이션을 통해 현재 처리 중인 단계와 다음 단계로 넘어가는 시점을 직관적으로 전달합니다. 상세 패널 열기와 실행 간 전환은 간결하고 빠르게 처리하며, 키보드 조작을 지원하고 운영체제의 동작 줄이기(`prefers-reduced-motion`) 설정을 존중합니다.

## 기존 화면과 API 연결

`web/` 디렉터리의 기본 화면은 산출물 조회와 작업 파일 편집 기능에 연결되어 있습니다. HTML에서는 정적 자산을 `/assets/styles.css`, `/assets/app.js` 경로로 로드합니다. 화면 라우팅에는 해시 경로(`#/...`)를 사용하며, 사용자 입력과 API 응답은 안전하게 텍스트로 렌더링합니다.

상단 내비게이션에서 산출물 조회와 작업 파일 편집 화면을 바로 열 수 있도록 구성하고, 홈, 문서 및 분석 Lab, RAG Playground, Trace, 실험 비교 화면도 함께 제공합니다. 모든 화면은 반응형 레이아웃과 키보드 접근성을 갖추고 빈 목록, 로딩, 오류, 저장 성공 상태를 명확히 표현해야 합니다. 실제 API를 호출해 데이터를 표시하며, 임의의 더미 실험 결과를 하드코딩하지 않습니다.

## 인증과 API 키 처리

- **세션 확인 (`GET /api/session`)**: `authentication_required`와 `editor_enabled` 상태를 반환합니다.
- **팀 인증**: 팀 비밀번호 또는 API 토큰은 마스킹된 입력창으로 받아 UTF-8 문자열을 Base64로 인코딩한 뒤 `X-Lab-Credential` 헤더로 전송합니다. (스크립트 호출 시에는 `X-Lab-Password` 또는 `X-Lab-Token` 헤더도 사용할 수 있습니다.) 브라우저는 현재 탭이 열려 있는 동안 인증 값을 기억합니다.
- **OpenAI 키**: 별도의 마스킹된 입력창에서 받아 브라우저 탭 단위로 임시 저장하며, 질의·임베딩·검색 요청을 보낼 때만 `X-OpenAI-Api-Key` 헤더에 담아 전송합니다.

## 화면별 API 명세

### 홈 / 산출물 / 작업 파일
- **홈 (`GET /api/overview`)**: 문서·인덱스·실험·실행 수와 작업 목록을 반환합니다.
- **산출물 목록 (`GET /api/artifacts`)**: `category=runs|experiments|traces|indexes|parsed`, `search`, `limit=50`, `offset=0` 파라미터를 받아 `path`, `format`, `byte_count`, `updated_at` 목록을 반환합니다.
- **산출물 상세 및 관리**:
  - `GET /api/artifacts/item?path=&row=1`: `path`, `format`, `data`, `rows`, `shape`, `dtype`를 반환합니다. JSONL과 NPY의 행 번호(`row`)는 1부터 시작합니다.
  - `GET /api/artifacts/download?path=`: 원본 산출물 파일을 다운로드합니다.
  - `POST /api/artifacts/import`: 과거 파일 산출물을 SQLite로 가져온 뒤 반환된 `count`로 가져오기 결과를 표시합니다.
- **작업 파일 편집**:
  - `GET /api/workspace/files`: 편집 가능한 파일의 상대 경로 목록을 반환합니다.
  - `GET /api/workspace/file?path=`: `path`, `text`, `revision`을 반환합니다.
  - `PUT /api/workspace/file?path=`: `text`와 직전 `revision`을 보내 저장합니다. 수정 중 상태 표시, 다시 불러오기, 버전 충돌(`409`), 구문 오류(`422`) 처리를 지원합니다.

### Playground / Trace / 실험
- **Playground**: `GET /api/indexes`, `GET /api/config/default`, `POST /api/query`를 사용합니다.
  - `POST /api/query` 요청 본문에는 `question`, `index_version`, `config`, `generate`와 선택 필드인 `gold_pages` 배열(`[[filename, page]]`)을 전달합니다.
  - `config.mode`는 `rag`, `llm_only`, `gold_context` 중 하나를 사용합니다.
  - 응답에서 답변, 검색 결과, 문맥, 전체 프롬프트, 인용 검증 결과, 소요 시간, `trace_id`를 받아 화면에 표시합니다.
- **Trace**: `GET /api/traces`로 최근 질문·인덱스 빌드·검색 Trace 목록을 조회하고, `GET /api/runs`, `GET /api/runs/{run_id}`, `GET /api/traces/{trace_id}`로 실행 기록과 단계별 상세 내역을 봅니다. 입력·출력의 `artifact` 키는 산출물 API를 통해 엽니다.
- **실험**: `GET /api/datasets`, `GET /api/experiments`, `GET /api/jobs`, `GET /api/experiments/{experiment_id}`로 목록과 비교 데이터를 조회합니다.
  - `POST /api/experiments`: `name`, `owner`, `dataset`, `config`, `purpose`, `hypothesis`, `parent_experiment_id`, `repeats`, `generate`, `enqueue`를 전달해 새 실험을 생성합니다.
  - `POST /api/experiments/{experiment_id}/judgements`: `run_id`와 `correct` 값을 보내 사람이 직접 정답 여부를 판정합니다.
  - `POST /api/indexes`: `config`와 `user`를 전달해 인덱스 빌드 작업을 대기열에 추가합니다.

### 문서(PDF) / 분석 Lab
- **PDF 뷰어**: `GET /api/documents`와 `GET /api/documents/{filename}/pages/{page}?strip_breadcrumb=true&extract_tables=false`를 사용합니다. 응답은 `document`, `page`, `toc`, `image`로 구성되며 `image`는 PNG 데이터 URL 형식입니다.
- **청킹·임베딩·검색 Lab**:
  - `POST /api/labs/chunking`: `filename`, `chunk`, `page`를 보내면 `stats`, `chunks`, `page_text`, `page_start`를 반환합니다.
  - `POST /api/labs/embedding`: `texts`, `embed`를 보내면 `model`, `dim`, `similarity`, `vectors`를 반환합니다.
  - `POST /api/labs/retrieval`: `question`, `index_version`, `config`를 보내면 답변 생성 없이 검색 결과만 반환합니다.

전체 요청·응답 스키마는 FastAPI의 `/docs`에서 확인할 수 있습니다. 웹 앱은 `/` 경로에서 제공되며, Docker 이미지 빌드 시 `web/` 디렉터리 파일이 함께 포함됩니다.
