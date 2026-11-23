# Antigravity 프런트엔드 작업 가이드

Brother RAG Research Lab은 Brother 프린터 매뉴얼의 검색과 답변 생성 과정을 연구하는 한국어 웹 작업 공간입니다. 화면 구성과 디자인은 Antigravity가 담당하며, FastAPI가 웹 프런트엔드와 백엔드 API를 동일한 주소에서 제공합니다.

## 초기 설계

첫 화면은 전체 흐름을 한눈에 볼 수 있는 **RAG 파이프라인 그래프**로 구성합니다. PDF 처리, 인덱스, 검색, 답변 생성, 인용 검증 단계를 연결하고, 사용자가 입력한 질문이 선택한 인덱스에서 어떻게 검색되는지 같은 그래프 위에 함께 표시합니다. 각 노드를 열면 해당 단계의 세부 내역을 확인할 수 있습니다. 시안용 예시 데이터에는 최근 실행, 실행 중, 성공, 실패 상태를 모두 포함합니다.

### 초기 화면 시안의 상호작용

- **그래프 위에서 바로 실행**: 그래프 화면에서 질문, 검색 방식(Dense·BM25·Hybrid), 인덱스, LLM을 즉시 선택할 수 있습니다. 기본으로 최근 실행 결과를 보여주고, 이전 기록을 고르거나 새 질문을 실행할 수 있도록 구성합니다. 새 질문을 실행하면 각 단계가 끝날 때마다 결과와 소요 시간이 실시간으로 표시됩니다.
- **인덱스 빌드 흐름**: 인덱스 버전을 전환하고, 청킹 및 임베딩 설정을 지정해 새 인덱스 빌드를 요청하는 흐름을 제공합니다. 빌드 진행 상태도 그래프에서 바로 확인할 수 있습니다.
- **단계 상세 및 인용 확인**: 단계 상세 패널의 첫 화면에는 **핵심 결과**와 **입력·출력**을 함께 배치하고, 실행 상태·소요 시간·오류 정보는 이어서 확인할 수 있게 합니다. 인용 항목을 선택하면 인용 문단을 상세 패널 상단에 먼저 보여주고, 해당 PDF 페이지 이미지와 추출된 텍스트를 같은 화면에 나란히 띄워 대조할 수 있게 합니다.
- **실행 비교**: 전체 실행 목록에서 두 건을 선택해 나란히 비교할 수 있으며, 각 실행의 질문·인덱스 버전·설정 버전을 명확히 구분해 표시합니다.
- **공유 설정 관리**: 공유 설정은 이름으로 선택하고, 같은 이름 아래에 새 버전을 추가하는 방식으로 관리합니다. 실행 기록에는 당시 사용한 설정 버전을 함께 표시합니다.
- **LLM 선택과 키 관리**: LLM 선택 옵션으로 `Mock`과 `OpenAI`를 제공합니다. 브라우저 세션에 API 키를 입력하면 `OpenAI`를 선택할 수 있고, 키를 입력하기 전에는 `Mock`으로 실행할 수 있습니다.
- **모션 및 접근성**: 애니메이션을 통해 현재 처리 중인 단계와 다음 단계로 넘어가는 시점을 직관적으로 전달합니다. 상세 패널 열기와 실행 간 전환은 간결하고 빠르게 처리하며, 키보드 조작을 지원하고 운영체제의 동작 줄이기(`prefers-reduced-motion`) 설정을 존중합니다.

## 기존 화면과 API 연결

`frontend/`의 React 코드를 `npm run build`로 빌드합니다. FastAPI는 `web/`의 HTML, 스타일시트, React 번들을 제공하며 앱은 `#pdf?doc=…&page=…` 같은 해시 경로를 사용합니다. `frontend/screens/`에서 화면 상태를 관리하고, `frontend/components/`에서 편집기와 미리보기를 공유합니다. HTTP 호출은 `frontend/lib/api.js`를 통합니다. 단계별 작업에서 PDF 쪽과 결과 행을 이동하면 해당 결과만 요청하고, 브라우저의 뒤로·앞으로 가기로 같은 위치를 다시 열 수 있습니다.

내비게이션에서 개요, 단계별 RAG 작업, Trace, 실험, PDF 분석, 청킹, 임베딩, 검색을 열 수 있습니다. 개요에서 최근 질의를 확인하고, 검색 탭에서 인덱스 빌드를 요청합니다. 원본 산출물과 벡터 행은 Trace와 검색 결과의 링크에서 엽니다. 모든 화면은 반응형 레이아웃과 키보드 접근성을 갖추고 빈 목록, 로딩, 오류, 저장 성공 상태를 명확히 표현해야 합니다. 실제 API를 호출해 데이터를 표시하며, 임의의 더미 실험 결과를 하드코딩하지 않습니다.

## 인증과 API 키 처리

- **세션 확인 (`GET /api/session`)**은 인증 필요 여부를 반환합니다. Google 로그인이 활성화되면 로그인 상태도 반환합니다.
- **Google 로그인**: 공용 서버에서는 해당 호스트의 Google 로그인 세션으로 보호된 API를 호출합니다.
- **OpenAI 키**는 현재 탭에 저장합니다. 모델 목록 조회와 질의·임베딩·검색 시 `X-OpenAI-Api-Key` 헤더로 전달합니다.

## 화면별 API 명세

### 홈 / 산출물
- **홈 (`GET /api/overview`)**: 문서·인덱스·실험·실행 수와 작업 목록을 반환합니다.
- **산출물 목록 (`GET /api/artifacts`)**: `category=runs|experiments|traces|indexes|parsed`, `search`, `limit=50`, `offset=0` 파라미터를 받아 `path`, `format`, `byte_count`, `updated_at` 목록을 반환합니다.
- **산출물 상세 및 관리**:
  - `GET /api/artifacts/item?path=&row=1`: `path`, `format`, `data`, `rows`, `shape`, `dtype`를 반환합니다. JSONL과 NPY의 행 번호(`row`)는 1부터 시작합니다.
  - `GET /api/artifacts/download?path=`: 원본 산출물 파일을 다운로드합니다.

### 질의 API / Trace / 실험
- **질의 API**: `GET /api/indexes`, `GET /api/config/default`로 실행 설정을 확인하고 `POST /api/query`로 질의합니다.
  - `POST /api/query` 요청 본문에는 `question`, `index_version`, `config`, `generate`와 선택 필드인 `gold_pages` 배열(`[[filename, page]]`)을 전달합니다.
  - `config.mode`는 `rag`, `llm_only`, `gold_context` 중 하나를 사용합니다.
  - 응답에는 답변, 검색 결과, 문맥, 전체 프롬프트, 인용 검증 결과, 소요 시간, `trace_id`가 포함됩니다.
- **Trace**: `GET /api/traces`로 최근 질문·인덱스 빌드·검색 Trace 목록을 조회하고, `GET /api/runs`, `GET /api/runs/{run_id}`, `GET /api/traces/{trace_id}`로 실행 기록과 단계별 상세 내역을 봅니다. 입력·출력의 `artifact` 키는 산출물 API를 통해 엽니다.
- **실험**: `GET /api/datasets`, `GET /api/experiments`, `GET /api/jobs`, `GET /api/experiments/{experiment_id}`로 목록과 비교 데이터를 조회합니다.
  - `POST /api/experiments`: `name`, `owner`, `dataset`, `config`, `purpose`, `hypothesis`, `parent_experiment_id`, `repeats`, `generate`, `enqueue`를 전달해 새 실험을 생성합니다.
  - `POST /api/experiments/comparison`: 저장한 단계 설정의 ID와 공통 질문으로 두 실험을 실행합니다.
  - `POST /api/experiments/{experiment_id}/judgements`: `run_id`와 `correct` 값을 보내 사람이 직접 정답 여부를 판정합니다.
  - `POST /api/indexes`: `config`와 `user`를 전달해 인덱스 빌드 작업을 대기열에 추가합니다.

### 문서(PDF) / 분석 Lab
- **PDF 뷰어**는 `GET /api/documents/{filename}`에서 목차와 페이지 수를 읽고, 화면 근처 쪽의 원본 이미지를 `GET /api/documents/{filename}/pages/{page}/image`에서 받습니다. 추출 본문은 `POST /api/labs/pdf`에서 별도로 요청합니다. `save=true`로 저장할 때는 문서 정보, 목차, 이미지도 기록에 포함됩니다. Trace와 검색 결과의 PDF 미리보기는 `GET /api/documents/{filename}/pages/{page}`에서 텍스트를 조회합니다.
- **청킹·임베딩·검색 Lab**:
  - `POST /api/labs/chunking`: `filename`, `page`, `parse`, `chunking`을 보내면 계층별 청크, 통계, 페이지 원문 및 문자 위치를 반환합니다.
  - `POST /api/labs/embedding`: `texts`, `embed: {op, params}`와 선택 필드 `query`를 보내면 모델, 차원, 유사도, 벡터를 반환합니다.
  - `POST /api/labs/retrieval`: `question`, `index_version`, `config`를 보내면 답변 생성 없이 검색 결과만 반환합니다.

저장된 분석 실행은 `GET /api/labs/history/{stage}`와 `GET /api/labs/history/{stage}/result`에서 조회합니다. 단계별 RAG 작업과 단계 작업 큐는 `/api/rag-work`를 사용합니다.

PDF 분석, 청킹, 임베딩 탭에는 저장된 버전 목록이 표시됩니다. 목록에서 버전을 고르면 같은 화면에 결과와 실행 설정이 열립니다. 청킹 화면에서는 입력으로 사용할 파싱 버전을 고르고, 임베딩 화면에서는 청킹 버전을 고릅니다. 저장 요청은 작업 큐에서 실행되며 완료된 버전이 목록에 나타납니다. 결과의 입력 버전 링크를 열면 사용한 설정과 당시 결과를 확인할 수 있습니다.

검색 화면에서는 공유 인덱스와 저장된 청킹·임베딩 버전 중 검색 데이터를 고릅니다. 청킹 버전에는 BM25를 적용하고, 임베딩 버전은 저장된 벡터에 대해 같은 모델로 질문을 임베딩해 검색합니다. 선택한 버전은 같은 화면의 이전 검색 결과에서도 확인할 수 있습니다.

전체 요청·응답 스키마는 FastAPI의 `/docs`에서 확인할 수 있습니다. 웹 앱은 `/` 경로에서 제공되며, Docker 이미지 빌드 시 `web/` 디렉터리 파일이 함께 포함됩니다.
