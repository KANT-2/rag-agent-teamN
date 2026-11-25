# Brother RAG Research Lab

Brother 프린터·복합기 한국어 매뉴얼(PDF 2종, 1,099쪽) 기반 기술지원 RAG 를 **직접 구현하고, 관찰하고, 실험으로 비교하는** 팀 공용 웹 실험실입니다.
LangChain/LlamaIndex 같은 고수준 RAG 프레임워크 없이 각 단계를 순수 Python 모듈로 구현했습니다.

```
PDF → Parsing → Chunking → Embedding → Qdrant        (offline, 인덱스 버전별 보존)
질문 → Query Processing → Dense / BM25 → RRF → Rerank → Context → Prompt → LLM → Citation Validation
                         └──────────── 모든 단계가 trace_id 로 기록됨 (입력·출력·설정·시간·오류) ────────────┘
```

## 빠른 시작 (로컬, Docker 없이)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
npm ci && npm run build                       # React 프런트엔드 (Node.js 24)
bash scripts/download_pdfs.sh                 # data/pdfs/ 에 PDF 2종
cp .env.example .env                          # OPENAI_API_KEY, OPENAI_MODEL, OPENAI_MODEL_B 입력

python -m scripts.build_index --config configs/baseline.yaml --user 홍길동   # CPU 약 5~6분 (e5-small)
python -m scripts.ask "MFC-L2800DW 토너 카트리지 교체 방법" --provider mock   # API 키 없이 확인
python -m scripts.ask "MFC-L2800DW 토너 카트리지 교체 방법"                    # OpenAI 로 답변

# 백엔드와 작업 큐 (각각 다른 터미널)
uvicorn app.api.main:app --port 8000          # http://localhost:8000
python -m app.workers.worker                  # 단계 실행, 인덱스 빌드, 배치 실험 처리
```

Qdrant: `QDRANT_URL` 이 없으면 `artifacts/qdrant_local/<index_version>/` 임베디드 모드로 동작합니다 (설치 불필요).

React 화면을 수정할 때는 `npm run dev`로 번들을 자동으로 다시 빌드한 뒤 브라우저를 새로고침하세요. 브라우저와 API는 FastAPI의 같은 주소에서 접속합니다.

## 공용 서버 배포 (Docker Compose)

이번 리팩터링 버전의 최초 운영 적용은 [운영 적용 절차](docs/production-rollout.md)를 따릅니다. 새 DB·Qdrant 저장소 선택, 배포 SHA 고정, 백업·검증·복구 명령을 포함합니다.

```bash
cp .env.example .env    # OpenAI 키와 Google OAuth 설정
bash scripts/download_pdfs.sh
docker compose up -d --build
docker compose exec worker python -m scripts.build_index --user admin   # 최초 1회 (명시적 실행)
```

| 서비스 | 역할 | 포트 |
|---|---|---|
| api | FastAPI · OpenAPI 문서 · 웹 프런트엔드 연결 | 8000 |
| worker | SQLite 작업 큐 처리 (단계 실행, 인덱스 빌드, 배치 실험) | – |
| qdrant | Vector Store (로컬호스트에만 바인딩) | 6333 |
| caddy | `--profile https` 일 때 HTTPS (LAB_DOMAIN) | 80/443 |

`./artifacts`, `./data`, `./scripts`, `./configs`는 호스트에 저장됩니다. API와 Worker가 같은 파일과 작업 큐를 사용합니다.
Google 로그인 후 **접속 설정 → 작업용 OpenAI API 키**에서 계정별로 키를 저장하고 교체하거나 삭제할 수 있습니다. 키 원문은 입력할 때만 브라우저를 거치며, 서버에는 암호화해 보관합니다.
단계 실행에 필요한 개인 API 키는 큐에서 암호화하며 작업이 끝나거나 취소되면 제거합니다. 같은 작업 스토리지의 `.work-job-key` 파일을 API와 Worker가 함께 사용합니다.

로컬에서 만든 인덱스를 Compose에서 열면 인덱스 빌드 명령이나 첫 벡터 검색 시 저장된 청크와 벡터를 현재 Qdrant 서버에 복원합니다.
기존 Qdrant 1.15 서버 볼륨을 유지하는 경우 `QDRANT_IMAGE`로 중간 마이너 버전의 최신 패치를 하나씩 적용한 후 기본 이미지 1.20으로 전환합니다. [Qdrant 업그레이드 문서](https://qdrant.tech/documentation/upgrades/)

## LLM (OpenAI)

**단계별 RAG 작업**에서 단계 설정을 편집하고 **다음**을 누르면 현재 설정이 적용되고 다음 화면으로 이동합니다.
파싱·청킹·문서 임베딩 단계의 **데이터 탭 결과 사용**을 선택하면 PDF 분석·청킹·임베딩 화면에 저장된 완료 결과를 검색하고 **선택한 결과 사용**으로 적용할 수 있습니다. 작업에 포함된 모든 PDF의 결과를 선택하며, 여러 PDF는 같은 단계 설정으로 만든 결과를 조합합니다. 청킹·임베딩 결과는 원래 사용한 앞 단계 결과도 함께 복사하고, 임베딩은 저장된 벡터로 색인해 모델을 다시 호출하지 않습니다. 로그인한 팀원은 작성자와 관계없이 저장된 결과를 조회하고 재사용할 수 있습니다. 원본 PDF가 변경된 결과, 중복·누락된 PDF 조합은 적용하지 않습니다. 단계별 작업의 임베딩 재사용은 마지막 청킹 계층 전체를 본문으로 임베딩한 단일 인덱스를 지원합니다.
단계별 RAG의 **팀 작업**에서 다른 작성자의 설정·결과·Trace를 조회하고, **내 작업으로 복사해 재현**으로 자신의 실행을 만들 수 있습니다. 원 작업의 설정 변경·실행·취소는 작성자가 수행합니다. 개인 API 키와 MCP 연결은 계정별로 유지합니다.
완료된 임베딩을 팀 인덱스로 묶으려면 **데이터 → 임베딩 → 공유 인덱스 만들기**에서 선택합니다. 단계별 RAG의 임베딩 완료 화면에서도 같은 버튼을 사용할 수 있습니다. 같은 설정의 여러 문서를 함께 선택할 수 있으며, 저장된 파싱·청킹·벡터를 재사용해 재계산하지 않습니다. 생성된 인덱스와 포함된 문서는 모든 사용자가 조회·검색하고 후속 작업에 재사용할 수 있습니다. 기존 개인 결과는 유지합니다. 원본 PDF부터 새로 만들려면 **검색 → 원본 PDF로 공유 인덱스 만들기**를 사용합니다.
질문 임베딩, 벡터 검색, BM25 등에서는 테스트 질문을 입력하고 **테스트 실행**으로 현재 입력값을 확인할 수 있습니다.
**답변 생성**에서 질문을 입력하면 저장된 문서 색인과 단계 설정으로 검색부터 인용 검증까지 실행합니다. **Trace 보기**와 **최근 답변 실행 결과**에서 모델 답변과 단계별 결과를 확인할 수 있습니다.

PDF 분석·청킹·임베딩·검색의 **새 항목 생성 폼**에서 별칭을 입력합니다. 비우거나 별칭 없이 생성된 기존 항목은 문서·질문, 설정, 생성 시각과 버전 식별자로 구분되는 이름을 자동 표시합니다. 목록과 입력 버전 선택에서 별칭으로 검색할 수 있고, 원래 버전 ID와 문서명도 유지합니다. 실험 → 새 실험에서는 저장된 데이터 버전을 별칭으로 검색해, 그 데이터를 그대로 쓰거나(기존 데이터 사용) 그 버전의 파싱·청킹·임베딩·검색 설정을 B의 값으로 고를 수 있습니다.

### 팀 이력·작성자 이름·로컬 결과

**설정 → 작성자 이름**에서 본인의 실제 이름을 등록합니다. 계정과 이름은 SQLite의 `team_members`에 저장하며, 기존 기록의 실행자 ID는 보존합니다. 파싱·청킹·임베딩·검색·팀 작업·Trace·실험에서 이름으로 표시하고 검색합니다. 운영자가 확인한 기존 계정의 이름은 `python -m scripts.team_members '계정@example.com' '작성자 이름'`으로 등록할 수 있습니다.

로컬 결과는 다음 명령으로 내보낸 후 **단계별 RAG 작업 → 로컬 결과 등록**에서 파일을 선택합니다. 실험별 PR 없이 설정·결과·벡터·Trace와 관련 평가셋을 등록합니다. 동일 원본 PDF가 공용 Lab에 있어야 하며, 등록 자체는 파싱·임베딩·답변 생성을 실행하지 않습니다. 같은 파일의 재등록은 중복을 만들지 않습니다. 원본의 실행 코드 SHA와 로컬 출처는 보존하고, 공용 등록자는 로그인 계정으로 기록합니다. 인증 정보와 개인 키는 포함하지 않습니다.

```bash
python -m scripts.export_lab_result --work-id 작업ID --output result.lab.json
python -m scripts.export_lab_result --experiment-id 실험ID --output experiment.lab.json
```

실험 A(대조군)와 B(실험군)에서 저장된 단계 버전의 설정을 선택할 수 있습니다. 기존 임베딩은 ‘기존 데이터 사용’으로 선택하면 앞 단계를 다시 계산하지 않습니다. B의 설정 변경은 변수 하나로 제한하고, 선택한 원본 버전 참조를 실험 이력에 저장합니다. 원본 결과 재사용과 설정만 가져와 새로 실행하는 동작은 실행 계획에서 확인합니다. 가설·데이터셋 버전·실행자·설정·지표·Trace는 기존 실험 및 결과 기록 기능에서 관리합니다.

실험 데이터의 등록·검토는 Lab에서 진행하며, 공식 설정·공용 기능의 코드 반영은 팀 검토 후 PR로 진행합니다. [저장된 33문항의 Top-10 누락 분석](docs/team-top10-gap-review-2026-11-25.md)

### 구독형 클라이언트에서 고정 결과 사용

단계별 RAG 작업에서 **MCP 연결 → 결과 고정**을 누르면 그 시점에 완료한 단계가 저장됩니다. 프롬프트 작성까지 끝낸 고정 결과를 여러 개 선택하고 **프롬프트 복사**를 누르면 Gemini, ChatGPT, Claude 등 원하는 채팅에 한 번에 붙여넣을 수 있습니다.

1. Lab에서 **MCP 주소**를 복사해 클라이언트에 등록합니다.
   - ChatGPT 웹에서 **플러그인 → Add custom MCP server**로 들어가 주소를 입력하고 OAuth 자동 등록(DCR)을 선택합니다. 개인 Pro는 읽기 연결을 지원하며, Business 및 Enterprise/Edu는 워크스페이스 권한이 적용됩니다. [ChatGPT 맞춤 MCP 안내](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
   - Codex CLI에서 `codex mcp add brother-rag --url <MCP 주소>`로 등록합니다. 이어서 `codex mcp login brother-rag`를 실행합니다. [Codex MCP 안내](https://developers.openai.com/codex/mcp)
   - Claude에서 **Customize → Connectors → Add custom connector**를 열어 같은 주소를 넣고, OAuth 클라이언트를 **Register automatically**로 설정합니다. [Claude 맞춤 커넥터 안내](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)
   - Gemini 웹에서 **Settings → Connected Apps → Add a custom app**에 같은 주소를 입력합니다. 현재 미국의 성인 개인 계정에서 활동 기록과 영어 설정이 필요합니다. [Gemini 커스텀 앱 안내](https://support.google.com/gemini/answer/17209137?co=GENIE.Platform%3DDesktop&hl=en-PR)
2. 클라이언트의 연결 화면이 열리면 Lab에서 **승인 코드 발급**을 눌러 일회용 코드를 입력합니다. 클라이언트마다 한 번 승인하면 기존 고정 결과와 이후 추가한 고정 결과를 읽을 수 있습니다. 예전에 결과 하나만 연결했다면 전체 고정 결과를 사용하기 위해 한 번 다시 승인합니다.
3. Lab의 **연결 해제**로 내 MCP 연결과 승인 코드를 폐기할 수 있습니다.

연결 화면에는 각 고정 결과의 문서명·고정 버전·ID가 표시됩니다. 원하는 결과를 선택하고 **MCP 조회 조건 복사**를 누르면 그 ID를 명시하는 요청문을 복사합니다. 이 선택은 복사 대상이며, 연결 권한은 내 고정 결과 전체입니다.

| 도구 | 문서·고정 결과 선택 |
|---|---|
| `list_snapshots` | 내 고정 결과를 최신 고정 순으로 나열. `source_files`, 버전, ID로 대상을 확인 |
| `get_snapshot`, `read_stage` | `snapshot_id`로 지정. 생략 시 가장 최근 고정 결과(동일 시각이면 ID 내림차순) |
| `search` | `snapshot_ids`와 정확한 문서명 `source_files`로 범위 지정. 생략한 조건은 내 고정 결과·문서 전체 |
| `fetch` | 검색이 반환한 `<snapshot_id>/<stage>:<행 번호>`를 그대로 지정 |

검색은 고정 결과마다 저장된 텍스트가 있는 첫 단계(컨텍스트 → 재정렬 → 결합 → 벡터 검색 → BM25 → 청킹 → PDF 분석)를 사용합니다. 키워드 일치 수, 행 순위, 최신 고정 순으로 최대 10건을 반환합니다. `scope`에 검색한 고정 결과와 단계·문서 조건을, 각 검색 결과에 `snapshot_id`, `source_file`, `stage`, `score`를 반환합니다. `read_stage`에도 선택된 고정 결과 메타데이터가 포함됩니다. 고정 이후 작업을 수정해도 이 결과는 바뀌지 않습니다.

#### MCP 서버 운영

Lab의 `.env`에서 `RAG_MCP_PUBLIC_URL`과 `RAG_MCP_LAB_URL`에 각각 MCP와 Lab의 HTTPS 주소를 지정합니다. 두 값에는 경로를 포함하지 않습니다. MCP는 Lab과 같은 SQLite DB를 사용합니다.

```bash
.venv/bin/uvicorn app.mcp.server:create_app --factory --host 127.0.0.1 --port 8504 --no-access-log
# Docker Compose에서 실행
docker compose --profile mcp up -d --build mcp
```

웹 클라이언트에서 연결하려면 MCP 전용 호스트를 표준 HTTPS 포트로 포워딩하세요. 이 호스트의 `/mcp`와 OAuth 경로는 모두 MCP 서비스(8504)로 전달합니다. 승인한 클라이언트에는 승인자의 고정 결과에 대한 읽기 권한이 부여됩니다.

- 즉시 실행하는 질의, 검색, 임베딩 요청에는 `X-OpenAI-Api-Key` 헤더로 개인 키를 전달할 수 있습니다.
- CLI, 배치 실험, 인덱스 빌드는 서버의 `OPENAI_API_KEY`를 사용합니다.
- `OpenAIProvider`는 Chat Completions API를 httpx로 호출합니다. API 키는 요청 헤더로 전송하고 요청 본문, 답변, 사용량을 Trace에 기록합니다.
- 모델명은 설정의 `generation.params.model`(LLM 요약 인덱스는 `represent.params.model`)에 적습니다. 환경변수로 채우지 않으므로 같은 설정이면 어느 서버에서나 `config_hash`가 같습니다. `.env`의 `OPENAI_MODEL` / `OPENAI_MODEL_B`는 화면의 모델 목록 기본값으로만 쓰입니다.
  두 모델을 비교하려면 같은 설정에서 `generation.params.model`만 바꾼 실험을 각각 실행합니다.
- 추론 모델이 출력 한도를 추론에 모두 써서 답변이 비면, `generation.params.retry_without_reasoning: true`일 때 같은 한도로 추론을 끄고 한 번 더 요청합니다(기준 설정은 켜 둠).
- 일부 모델이 `temperature` 를 거부하면 자동으로 빼고 재시도하고, 그 사실을 Trace 에 기록합니다.
- 비용: `configs/pricing.example.yaml` 을 `configs/pricing.yaml` 로 복사하고 **공식 가격표에서 확인한 단가**를 넣으면 계산됩니다 (없으면 비용 = 미설정).
- `generation.op`에 `mock`을 지정하면 API 키 없이 전체 흐름을 실행할 수 있습니다.
- OpenAI 임베딩을 쓰려면 해당 인덱스의 `embedder.op`에 `openai`를, `embedder.params.model`에 모델명을 지정합니다.

## 웹 API

`/`에서 웹 실험실을 엽니다.

`/docs`에서 산출물, PDF, 검색 Lab, 질문, Trace, 실험 API를 확인하고 호출할 수 있습니다. 프런트엔드는 `/api` 경로를 사용합니다. [Antigravity 프런트엔드 작업](docs/antigravity-frontend.md)

### Google 로그인

`GOOGLE_OAUTH_ENABLED=1`로 켭니다. `.env.example`의 Google OAuth 항목에 승인된 웹 클라이언트, 앱 전용 세션 서명 키, 접근을 허용할 계정 목록을 설정합니다. Google Cloud의 웹 클라이언트에 배포마다 실제 HTTPS 주소의 `/api/auth/google/callback`을 등록하고 그 주소를 `GOOGLE_OAUTH_REDIRECT_URI`와 일치시킵니다.

웹에서 Google로 로그인하면 해당 호스트의 세션으로 API를 사용할 수 있습니다. 웹과 API 호스트를 따로 운영한다면 호스트별로 로그인합니다. API 호스트에 `RAG_SERVE_WEB=0`을 설정하면 루트는 `/docs`로 이동하고 웹 화면 자산은 제공하지 않습니다. 세션 쿠키를 사용하는 쓰기 요청의 `Origin`은 해당 배포 주소와 같아야 합니다. OAuth를 끈 FastAPI는 로컬에서 실행합니다. [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)

### 기존 개인 API 키

개인 키(`rlab_…`)를 보내면 발급자 계정으로 랩 기록을 조회할 수 있습니다. 키는 `RAG_API_KEY_TTL_DAYS`일(기본 30일) 동안 유효합니다. 로그인한 브라우저에서 `GET /api/api-key`로 상태를 조회하고, 같은 출처에서 `POST /api/api-key`로 발급 또는 교체하거나 `DELETE /api/api-key`로 폐기할 수 있습니다. 원문은 발급 응답에 한 번만 표시되며 DB에는 해시가 저장됩니다.

```bash
curl https://<랩 주소>/api/runs -H "Authorization: Bearer rlab_..."
```

## RAG League 공식 제출

Web의 **공식 제출**에서 단계별 RAG 작업을 고르면 완료된 현재 작업 색인을 그대로 선택할 수 있습니다. 개인 작업 색인과 같은 설정의 공유 색인을 지원하며, QSG 등 추가 문서가 있어도 별도 호환 색인을 만들지 않습니다. 공식 문서·모델 기준과의 차이는 제출을 막지 않는 경고로 표시합니다. 완료된 색인, 색인 데이터의 무결성, 작업 접근 권한, 배포 주소와 **채점용 OpenAI API 키**는 실행에 필요합니다. 채점용 키는 Runner의 질문 처리에 사용합니다.

**제출 확정**은 선택한 설정, 색인 버전과 배포 커밋을 고정합니다. Portal에 표시된 Base URL과 40자리 SHA를 입력하고 Preflight를 실행합니다. Portal 평가가 끝나면 Web에서 **평가 종료**를 선택할 수 있습니다.

- 통합 서버는 Web과 함께 `GET /health`와 `POST /agent/invoke`를 제공합니다. `RAG_SUBMISSION_BASE_URL`은 Portal에서 접근할 통합 서버의 Base URL로 지정합니다. 컨테이너에서는 배포 코드의 SHA를 `GIT_COMMIT_SHA`로 전달합니다.
- **제출 → Runner 인증**에서 팀 Bearer 토큰을 발급하고 Portal의 **Agent 설정**에 등록합니다. 토큰 원문은 발급할 때만 표시되며 서버에는 해시만 저장됩니다. 화면에서 인증을 설정하기 전에는 선택적으로 `RAG_RUNNER_BEARER_TOKEN`을 초기값으로 사용합니다.
- Web에서 저장한 채점용 키는 SQLite 옆의 서버 전용 파일에 암호화해 보관합니다. 같은 영구 저장소로 재시작하면 키를 다시 사용할 수 있습니다. 저장된 키가 없으면 서버 환경의 `RAG_GRADING_OPENAI_API_KEY`를 사용합니다.

## 파이프라인 설정: 고정 골격 + 연산자

단계 순서는 고정이고, 칸마다 등록된 연산자(기법)를 골라 쌓습니다. 설정 예시: [`configs/baseline.yaml`](configs/baseline.yaml), [`configs/examples/`](configs/examples/).

```
parse → chunking.levels[] → indexes[] → query[] → retrieval[] → post[] → context → prompt → generation → validation
(파싱)   (청킹 계층)         (인덱스)    (질문 처리) (검색 단계)  (후처리)  (문맥)    (프롬프트) (생성)        (검증)
```

| 칸 | 기본 연산자 |
|---|---|
| 파싱 | `pymupdf` · `pdfplumber` · `pymupdf4llm` |
| 청킹 단계 | 경계: `split_sections`(목차 깊이) · `split_pages` · `split_model_blocks` · `split_regex` / 크기: `fixed` · `recursive`(구분자, 정규식 가능) · `sentences` (단위 chars·tokens) / 합치기: `merge_small` |
| 인덱스 표현 | `text`(섹션 경로·모델명 붙이기) · `title` · `lead` · `llm_summary`(요약 인덱스, 캐시됨) |
| 임베딩 | `sentence_transformers` · `openai` · `hash` (없으면 BM25 전용 인덱스) |
| 질문 처리 | `normalize` · `detect_models` · `regex_replace` |
| 검색기 · 융합 | `dense` · `bm25` / `rrf` · `weighted`(점수 정규화 가중합) |
| 후처리 | `rerank` · `expand_parent` · `expand_section` · `expand_neighbors` · `mmr` · `limit` · `min_score` |
| 문맥 · 프롬프트 · 생성 · 검증 | `budget` / `manual_qa` · `custom`(지시문 직접 작성) / `openai` · `mock` / `citations` |

- **계층 청킹**: 계층을 둘 이상 두면 아래 계층(`within`)은 부모 청크 안에서만 잘립니다. 청크마다 `level`, `parent_id`, `child_ids`가 남고, 벡터 행 ↔ 청크 ↔ 부모 ↔ 원문 위치를 `vector_manifest.jsonl`에서 따라갈 수 있습니다.
- **다단계 검색**: 검색 단계의 `scope`에 앞 단계 이름을 적으면 그 결과(또는 그 부모·자식) 안에서만 찾습니다. 예) 목차 인덱스로 섹션 3개를 고른 뒤 그 안의 작은 청크에서 찾기(toc_routed).
- **확장**: `expand_parent`(작게 찾고 크게 넘기기), `expand_section`, `expand_neighbors`는 확장된 결과에 `expanded_from`(원래 결과 청크)을 남깁니다.
- **프리셋**: 기본 · 하이브리드+재정렬 · 부모-자식 · 2단계 · 2단계+LLM 요약 (`GET /api/config/presets`, 웹의 '구조 프리셋').
- **웹 화면**의 인덱스 빌드, 질의 실행, 청킹 탭은 같은 단계 편집기를 씁니다. 각 편집기는 `POST /api/config/resolve`로 설정을 검사합니다. 실험 화면에서는 단계별로 저장한 설정을 선택합니다.
- **질의 실행**: 실행 설정의 인덱스 부분은 고른 인덱스의 것으로 맞춥니다(기록되는 설정 = 실제로 쓴 인덱스). 검색 단계가 그 인덱스에 없는 인덱스·계층을 가리키면 인덱스 구조에 맞는 기본 검색 단계로 바꾸고 `config_notes`로 알려 줍니다.
- **Trace**: 연산자 호출마다 단계가 하나씩 남고, 단계마다 `depends_on`(받은 앞 단계)과 `operator`(칸.연산자)가 기록됩니다. 그래프는 이 의존 관계로 그리되 이미 다른 경로로 이어진 직접 간선은 생략합니다. 예를 들어 질문 처리 → 질문 임베딩 → 벡터 검색이 있으면 질문 처리 → 벡터 검색을 다시 그리지 않습니다. 화면 너비에 맞춰 흐름을 여러 줄로 배치합니다. 목록은 전체 기록을 기본으로 보여 주며 개인 작업 단계도 유형·질문으로 찾을 수 있습니다.
- CLI 덮어쓰기: `--set chunking.levels.child.steps.recursive.params.size=300`, `--set retrieval.search.top_k=20` (목록은 번호·이름·연산자 이름으로), 빠른 조정 `--method hybrid`, `--top-k 5`, `--rerank`.

### 새 기법 추가 (개발자)

외부 Codex·Luna의 PDF 분석 결과는 파싱의 **직접 입력 (외부 PDF 분석)**에서 JSON으로 붙여 넣을 수 있습니다. **구조 보존 (표·절차)** 파싱과 **구조 단위 (표 행·절차)** 청킹, **범위를 지키는 작은 청크 병합**, **직접 입력 (외부 청크 목록)**도 연산자로 제공합니다. 입력 형식과 조합은 [외부 PDF 분석 입력 안내](docs/external-pdf-analysis.md)를 참고하세요.

`app/operators/` 아래에 파이썬 파일을 하나 두고 `@operator`로 등록하면, 서버를 다시 시작했을 때 웹의 '단계 추가' 목록·파라미터 폼·설정 검사·Trace 단계·캐시·해시에 자동으로 붙습니다.

```python
# app/operators/my_ops.py
from pydantic import BaseModel, Field
from app.operators import operator

class Params(BaseModel):
    window: int = Field(1, ge=0, le=5, title="앞뒤 청크 수", description="화면 도움말로 보입니다")

@operator("post", "keep_top_section", "같은 섹션만 남기기", Params, "1위와 같은 섹션의 결과만 남깁니다.")
def keep_top_section(hits, p, ctx):
    top = hits[0].section_path if hits else None
    return [h for h in hits if h.section_path == top]
```

칸마다 함수 형태가 정해져 있습니다(`app/operators/__init__.py` 문서 참고). 캐시가 필요한 무거운 연산자는 `cache="retrieval"`처럼 캐시 정책 이름을 줍니다. 결과가 실행 키·주소에 따라 달라지는 연산자(OpenAI 호환 API 호출)는 `provider_scoped=True`를 주면 실행기가 키·주소마다 캐시를 나눕니다. 테스트에서 잠시만 등록하려면 `with operators.registered(Operator(...)):`를 씁니다.

## 웹에서 두 설정 비교하기

문서 분석의 PDF·청킹·임베딩·검색 탭과 질의 실행의 답변 설정에서 각각 설정을 이름 붙여 저장합니다. 답변 설정에는 문맥 구성, 프롬프트, 모델과 검증이 들어갑니다. **실험 → 새 실험**은 한 화면에서 다음 순서로 만듭니다.

1. 평가셋(정답 쪽으로 Hit@5·MRR 계산)을 고르거나 질문을 직접 입력합니다.
2. 기준 A를 팀 기본 설정이나 기존 실험에서 시작합니다. 팀 기본에서 시작하면 A의 데이터를 설정대로 새로 만들거나 기존 데이터(공유 인덱스, 데이터 탭에 저장한 임베딩 결과)를 그대로 씁니다. 기존 데이터를 쓰면 파싱·청킹·임베딩을 다시 하지 않습니다.
3. B에서 바꿀 **한 가지**(단계 하나 또는 데이터 하나)를 고릅니다. 두 단계 이상 다른 데이터는 고를 수 없습니다. 같은 평가셋으로 끝난 기존 실험을 A로 고르면 A는 다시 실행하지 않고 B만 실행합니다.
4. 목적·가설·예상 결과·반증 기준을 적습니다. 만들기 전에 서버가 확인한 실행 계획(A 재사용 여부, A·B 데이터, B에서 바뀌는 항목)이 표시됩니다.

B 없이 A만 실행할 수도 있습니다. 기존 실험에서 시작하면 같은 설정과 데이터로 다시 실행합니다(재현). API는 `POST /api/experiments/plan`(실행)과 `POST /api/experiments/plan/preview`(확인)입니다.

질문별 **답변 나란히 보기**에서 각 설정의 최종 답변과 검색 출처를 확인합니다. 직접 입력한 질문과 실행에 사용한 설정은 SQLite에 저장됩니다. Mock으로 실행하면 테스트 답변으로 표시됩니다.

## 출처 추적

- 인덱스 빌드는 `indexes/<버전>/vector_manifest.jsonl`에 벡터 행(`vector_row`, 0부터 = `vectors.npy` 행 = Qdrant point id)마다 인덱스 이름, 청크 ID·계층·부모, 문서, PDF·인쇄 쪽, 섹션 경로, 문자 위치, 적용 모델과 근거, 임베딩에 넣은 텍스트를 기록합니다. 인덱스가 여러 개면 한 행렬·한 컬렉션에 이어 붙이고 `index`로 구분합니다.
- `repr.jsonl`(인덱스별 색인 텍스트), `docs.jsonl`(문서 원문, 섹션·이웃 확장에 사용)도 함께 저장합니다.
- 조회: `GET /api/indexes/<버전>/vectors/<행>`, `GET /api/indexes/<버전>/provenance?chunk_id=…`. 예전 인덱스도 `chunks.jsonl` 순서로 같은 행 번호를 계산합니다.

## 단계별 캐시

- 설정 `cache`: `enabled`(전체) + 단계별 모드 `read_write`(기본) · `read`(읽기만) · `write`(항상 새로 계산해 덮어쓰기) · `bypass`(사용 안 함).
  - 오프라인: `pdf_parsing`(PDF SHA256 + 파싱 설정), `embedding`(청크 텍스트 + 임베딩 설정, 텍스트마다), `index`(같은 `index_version` 재사용, `write`/`bypass`면 다시 빌드)
  - 온라인: `query_embedding`(질문 + 임베딩 연산자), `retrieval`(검색기·융합 연산자와 파라미터 + 질문 + 인덱스 + 범위·필터), `reranking`(재정렬 연산자 + 질문 + 후보), `llm_generation`(프롬프트 메시지 + 공급자·모델 + temperature + max_output_tokens), `summary`(인덱스 표현용 LLM 요약)
  - 검색 결과가 캐시에서 나오면 질문 임베딩은 계산하지도 않습니다.
- `cache`는 실행 정책이라 `config_hash`에 포함하지 않습니다. 인덱스를 재빌드하면 새 버전이 저장되고 기존 실행은 원래 버전을 계속 참조합니다.
- 지연 시간·모델 비교처럼 순수 실행 시간이 필요하면 캐시를 끕니다: `python -m scripts.run_experiment ... --no-cache`, `python -m scripts.ask "..." --no-cache`, 웹의 '캐시 사용' 해제.
- 단계 기록(`stage_traces`)에 `cache_hit`(NULL=안 씀, 0=미적중, 1=적중), `cache_key`, `cache_saved_ms`, `cache_saved_cost`가 남고, 실험 요약의 `cache`에 단계별 적중률·아낀 시간·비용이 들어갑니다.
- 캐시는 `artifacts/lab.sqlite3`의 `cache_entries` 표에 저장합니다. `GET /api/cache`로 조회하고 `DELETE /api/cache?stage=<단계>`(없으면 전체)로 비웁니다. 웹 개요의 '캐시' 영역에서도 비울 수 있습니다.

## 산출물 저장 및 조회

산출물은 `artifacts/lab.sqlite3`에 저장합니다. `/api/artifacts`에서 검색하고, PDF 파싱과 청크는 레코드 단위로, 벡터는 행 단위로 열거나 다운로드할 수 있습니다.
벡터 검색은 Qdrant에서 실행하고 인덱스 복원용 벡터 스냅샷은 SQLite에 저장합니다.

SQLite 테이블·제약·인덱스는 `app/storage/models.py`의 SQLAlchemy ORM 모델로 정의합니다. `app/storage/db.py`가 세션 수명과 트랜잭션을 관리하며 JSON 열은 객체로 읽고 씁니다. 이전 스키마를 자동 변환하지 않으므로, 스키마 변경 전 DB가 있다면 API·Worker·MCP를 중지한 뒤 보존하고 로컬 실행의 `RAG_DB_PATH`를 새 파일 경로로 바꿉니다. Docker 실행은 [운영 적용 절차](docs/production-rollout.md)의 Compose override를 사용합니다. 모든 프로세스가 같은 DB 경로를 사용해야 합니다.

## 실험하는 법

```bash
python -m scripts.run_experiment --dataset smoke --name dense --owner 홍길동
python -m scripts.run_experiment --dataset smoke --name hybrid --owner 홍길동 \
       --parent <위 experiment_id> --method hybrid
```

- 실험 설정은 실행 후 변경 불가 → 복제해서 새 실험. `changed_fields` 에 변경 요소가 자동 기록됩니다.
- 파싱·청킹 계층·인덱스(표현·임베딩) 설정이 바뀌면 새 `index_version` 이 만들어지고 기존 인덱스는 유지됩니다.
- `--generate` 없이 실행하면 검색 지표만 계산합니다 (API 비용 0).
- 식별자: `experiment_id`, `run_id`, `trace_id`, `index_version`, `dataset_version`, `pipeline_config_hash`, `git_commit_sha`.

## 평가 데이터

`data/eval/<이름>.jsonl` (한 줄 = 한 문항, 스키마는 `app/schemas/models.py: EvaluationCase`).

- `smoke.jsonl` — 동작 확인용 6문항. 정답 페이지는 PDF **목차(TOC) 섹션 범위**로 자동 지정했습니다 → **팀 검토 필요**, 공식 성능 근거로 쓰지 마세요.
- `official_dev.jsonl.template` — 대회 공개 10문항을 이 형식으로 입력하세요 (`origin: official_dev`). 정답 근거 페이지는 실제 PDF 로 확인 후 입력.
- 평가 단위는 **페이지** `(source_file, pdf_page)` 입니다. 청크 크기를 바꿔도 같은 정답으로 비교할 수 있습니다.

## 테스트

```bash
pytest                                   # 단위 + 파이프라인 (API 키/모델 다운로드 불필요, 샘플 PDF 사용)
pytest -m integration tests/integration/test_real_pdfs.py  # 실제 PDF 파싱
npm run test:e2e                          # 11개 화면·버튼·실제 API/워커 E2E (격리 DB)
npm run test:e2e:google                   # Google 세션·키 이전·사용자 격리 E2E
```

브라우저 설치는 [E2E 실행 안내](tests/e2e/README.md), 화면·버튼별 검증 결과는 [E2E 검사 보고서](docs/e2e-report.md)를 참고하세요.

## 디렉터리

```
app/
  operators/   연산자 등록부(__init__.py) · 칸별 기본 연산자 (chunk_ops, parse_ops, embed_ops, represent_ops, query_ops,
               retrieve_ops, post_ops, answer_ops) — 새 기법은 여기에 파일 추가
  core/        parsing · chunking(levels.py 계층 엔진) · embedding · retrieval(BM25, tokenizer) · fusion(RRF) · reranking · generation · validation
  pipeline/    offline.py(인덱스 빌드) · online.py(연산자 실행기) · index_store.py(계층·계보 로딩) · presets.py(프리셋·인덱스 맞추기)
  experiments/ runner.py      evaluation/ metrics.py, dataset.py
  observability/ tracer.py    storage/ db.py(SQLite WAL) · artifacts.py(원자적 저장) · vector_store.py(Qdrant)
  schemas/     공통 Pydantic 모델      workers/ SQLite 작업 큐      api/ FastAPI
configs/ data/ artifacts/ tests/ docs/ scripts/
```

원리 설명(BM25·코사인·RRF·MRR 수식과 계산 예, 설계 결정)은 [`docs/`](docs/) 를 보세요.
