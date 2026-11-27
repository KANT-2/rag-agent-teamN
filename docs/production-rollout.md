# 리팩터링 버전 운영 적용 절차

최초 ORM 전환은 **새 SQLite DB와 새 Qdrant 저장소로 시작**했습니다. 현재 운영 저장소에는 실제 요청 31개와 사용자 인증 정보를 선별 이관했습니다. 이후 앱만 업데이트할 때는 현재 DB·Qdrant 저장소를 그대로 사용합니다. 기존 전체 저장소는 복구용으로 보존하며, 선별 이관 절차는 문서 끝의 관리형 프로세스 운영 항목을 참고합니다.

아래 절차는 저장소의 Docker Compose 구성을 기준으로 합니다. 기존 서비스가 있으면 중지 후 전환하는 방식이며, 현재처럼 미운영 상태라면 기존 서비스 중지·복구용 기록 단계는 건너뜁니다. 명령은 배포 서버의 저장소 루트에서 같은 Bash 세션으로 실행하고, 실패한 단계가 있으면 다음 단계로 넘어가지 않습니다.

## 1. 배포할 코드를 확정한다

개발 작업 디렉터리에서 리팩터링 변경과 이 문서·override 예제의 새 파일까지 검토한 뒤 커밋하고 원격 `main`에 반영합니다. 배포 대상은 이 커밋의 **40자리 SHA**로 고정합니다. 커밋되지 않은 코드에 기존 `HEAD` SHA만 붙여 배포하지 않습니다.

```bash
git status --short
git diff --stat
git add -A
git diff --cached --check
git diff --cached --stat
git commit -m "Refactor RAG pipeline and unify background jobs"
git push origin main
git rev-parse HEAD
```

2026년 11월 23일 로컬 검증에서 백엔드 178개, 실제 PDF 통합 테스트 2개, 프론트엔드 빌드 및 정적 검사를 통과했습니다. 임시 DB와 실제 Worker를 사용한 브라우저 검사에서 다중 PDF 작업의 파싱·청킹·해시 임베딩·Mock 답변 생성, 취소·비교, 실험 노트 충돌·지연 저장도 확인했습니다. 실제 OpenAI 호출과 운영 서버의 Docker 이미지 빌드·기동은 아래 배포 검증에 포함됩니다.

## 2. 이전 배포를 기록하고 백업한다

Docker Engine과 Compose 플러그인이 설치된 서버에서 프로젝트 이름을 확인합니다. 운영 중인 설치의 프로젝트 이름, 실제 배포 SHA, 사용한 Compose 파일·프로필, 외부 HTTPS 프록시 구성을 기록합니다. 배포 서버의 `HEAD`와 실행 중인 이미지가 같은 버전인지 확인한 뒤 이전 SHA를 기록합니다.

```bash
docker compose version
docker compose ls
git status --short
```

기존 서비스가 있으면 외부 요청을 중단하고 실행 중인 작업을 끝낸 뒤, **기존 배포에 사용한 Compose 명령**으로 API·Worker·MCP·Caddy·Qdrant를 모두 중지합니다. 예를 들어 기본 파일과 두 프로필을 사용했다면 다음과 같습니다. `RAG_PREVIOUS_PROJECT`에는 조회한 실제 이름을 넣습니다.

```bash
export RAG_PREVIOUS_PROJECT='기존-프로젝트-이름'
export RAG_PREVIOUS_SHA='기존-배포의-40자리-SHA'

docker compose -p "$RAG_PREVIOUS_PROJECT" -f docker-compose.yml \
  --profile https --profile mcp stop
```

모든 SQLite 쓰기 프로세스가 멈춘 뒤 백업합니다. 별도의 호스트 프로세스로 API·Worker·MCP를 실행했다면 그것도 먼저 중지합니다. 신규 설치에서도 기존 개발용 `artifacts`가 있으면 함께 보존합니다. 처음 설치해 `.env`가 없다면 먼저 `.env.example`을 복사해 만듭니다.

```bash
umask 077
export RAG_BACKUP_DIR="$PWD/../rag-backup-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$RAG_BACKUP_DIR" artifacts
cp -p .env "$RAG_BACKUP_DIR/.env"
tar -czf "$RAG_BACKUP_DIR/storage.tar.gz" artifacts configs scripts data
```

`artifacts`에는 SQLite의 WAL·SHM 파일, `.work-job-key`, DB별 채점용 키 파일도 들어 있습니다. 일부 파일만 복사하지 않고 디렉터리 전체를 보존합니다. 기존 Compose 프로젝트의 이미지와 Qdrant·Caddy 볼륨도 복구가 끝날 때까지 유지합니다.

백업에는 자격 증명이 포함되므로 운영자만 읽을 수 있는 위치에 보관합니다.

## 3. 배포 커밋과 운영 환경을 선택한다

배포 서버에 미커밋 변경이 없는지 확인하고 1단계의 SHA를 체크아웃합니다. 아래 자리표시자는 실제 값으로 바꿉니다.

```bash
export RAG_RELEASE_SHA='배포할-40자리-커밋-SHA'
[[ "$RAG_RELEASE_SHA" =~ ^[0-9a-f]{40}$ ]]
test -z "$(git status --porcelain)"
git fetch origin main
git switch --detach "$RAG_RELEASE_SHA"
test -z "$(git status --porcelain)"
test "$(git rev-parse HEAD)" = "$RAG_RELEASE_SHA"
```

`.env`에서 다음 값을 운영 환경에 맞게 설정합니다. 기존 파일은 유지하면서 필요한 값만 편집합니다.

| 설정 | 적용 값 |
|---|---|
| `LAB_DOMAIN` | Lab의 실제 도메인. DNS와 80·443 포트가 이 서버를 향해야 합니다. |
| `GOOGLE_OAUTH_ENABLED` | 공용 서비스에서는 `1` |
| Google OAuth 클라이언트·세션 키 | 클라이언트 ID·비밀키, 32자 이상의 앱 전용 세션 키 |
| `GOOGLE_OAUTH_REDIRECT_URI` | `https://실제-Lab-도메인/api/auth/google/callback` |
| `GOOGLE_OAUTH_ALLOWED_EMAILS` 또는 `GOOGLE_OAUTH_HOSTED_DOMAINS` | 로그인 허용 계정 또는 Workspace 도메인 |
| `OPENAI_API_KEY` | 서버에서 모델을 호출할 때 쓰는 키. 개인 작업용 키는 로그인 후 별도로 저장할 수 있습니다. |
| `OPENAI_MODEL`, `OPENAI_MODEL_B` | 화면 모델 목록의 기본값. 실제 실행 모델은 파이프라인 설정의 `params.model`에 명시합니다. |
| `RAG_SUBMISSION_BASE_URL` | 공식 제출을 사용할 경우 Portal이 접근할 Lab HTTPS 주소 |
| `RAG_MCP_PUBLIC_URL`, `RAG_MCP_LAB_URL` | MCP를 사용할 경우 각각의 실제 HTTPS origin. `/mcp` 등 경로는 붙이지 않습니다. |

기본 Compose는 API의 8000 포트를 호스트에 게시합니다. HTTPS 프록시를 통해 운영할 때 외부 접근은 프록시로 들어오게 하고, 호스트의 8000 포트는 방화벽 등 배포 환경의 접근 제어로 제한합니다.

## 4. 새 저장소와 Compose 프로젝트를 지정한다

기존 `docker-compose.yml`은 `RAG_DB_PATH=/lab/artifacts/lab.sqlite3`를 `environment`에 고정합니다. 따라서 **`.env`의 `RAG_DB_PATH`만 바꿔서는 Docker의 DB가 전환되지 않습니다.** 아래 [운영용 override 예제](examples/compose.production.yml)를 기본 파일 뒤에 적용합니다. Compose의 `environment`가 `env_file`보다 우선하는 동작은 [Docker 공식 문서](https://docs.docker.com/compose/how-tos/environment-variables/envvars-precedence/)에 설명돼 있습니다.

최초 전환용으로 사용한 적 없는 이름을 선택합니다. 저장소 이름은 소문자·숫자·`-`·`_`만 사용하고, 새 Compose 프로젝트 이름도 기존 프로젝트와 다르게 지정합니다.

```bash
export RAG_RELEASE_ID='prod20261123'
export RAG_PROD_PROJECT='brother-rag-prod20261123'

[[ "$RAG_RELEASE_ID" =~ ^[a-z0-9][a-z0-9_-]*$ ]]
test ! -e "artifacts/$RAG_RELEASE_ID"
docker ps -a --filter "label=com.docker.compose.project=$RAG_PROD_PROJECT" --format '{{.Names}}'

prod_compose() {
  docker compose -p "$RAG_PROD_PROJECT" \
    -f docker-compose.yml -f docs/examples/compose.production.yml \
    --profile https --profile mcp "$@"
}

prod_compose config --quiet
```

`docker ps -a`의 조회 결과가 비어 있어야 합니다. 같은 이름의 실행 중이거나 중지된 컨테이너가 있으면 다른 프로젝트 이름을 선택합니다.

이 구성에서 API·Worker·MCP는 모두 다음 값을 사용합니다.

- 호스트 저장 위치: `artifacts/prod20261123/`
- 컨테이너의 산출물 저장 위치: `/lab/artifacts/prod20261123/`
- SQLite: `/lab/artifacts/prod20261123/lab.sqlite3`
- 실행 코드의 표시 SHA: `RAG_RELEASE_SHA`를 `GIT_COMMIT_SHA`로 전달한 값

새 프로젝트 이름을 사용하면 Qdrant의 이름 있는 볼륨도 새로 생성됩니다. 새 DB와 이전 Qdrant를 섞어 쓰면 같은 이름의 컬렉션과 SQLite 기록이 어긋날 수 있어, 최초 전환에서는 둘 다 분리합니다. 볼륨에 별도의 `name`이나 `external` 설정을 추가한 환경에서는 그 공유 설정도 확인해 새 저장소를 선택합니다.

이번 전환 이후 같은 스키마로 앱만 업데이트할 때는 `RAG_RELEASE_ID`와 프로젝트 이름을 유지해 데이터를 이어갑니다. 이번에는 스키마가 바뀌므로 새 저장소로 전환합니다.

## 5. 이미지를 빌드하고 새 DB를 초기화한다

```bash
prod_compose build api worker
prod_compose up -d qdrant

prod_compose run --rm --no-deps api python -c \
  'from qdrant_client import QdrantClient; QdrantClient(url="http://qdrant:6333").get_collections(); print("Qdrant ready")'

prod_compose run --rm --no-deps api python -c \
  'from sqlalchemy import func, select; from app.storage import db; from app.storage.models import Job; assert db.scalar(select(func.count()).select_from(Job)) == 0; db.rows(select(Job.owner, Job.credential, Job.cancel_requested).limit(0)); print("New ORM schema ready")'
```

Qdrant 시작 직후 연결에 실패하면 로그를 확인하고 준비가 끝난 뒤 연결 확인을 다시 실행합니다. `New ORM schema ready`가 나오지 않으면 DB 경로와 마운트를 확인하고 진행을 중단합니다.

API·Worker를 시작한 뒤 두 서비스의 DB 경로와 SHA가 일치하는지 확인합니다.

```bash
prod_compose up -d --no-build api worker
prod_compose exec -T api printenv RAG_DB_PATH RAG_ARTIFACT_DIR GIT_COMMIT_SHA
prod_compose exec -T worker printenv RAG_DB_PATH RAG_ARTIFACT_DIR GIT_COMMIT_SHA
prod_compose ps
prod_compose logs --tail=100 api worker qdrant
curl --fail --silent --show-error http://127.0.0.1:8000/health
```

`/health`의 기대 응답은 `{"status":"ok"}`입니다. 이 경로는 API가 응답하는지만 확인하므로, 다음 단계의 Worker 실행과 검색 확인도 완료해야 합니다.

## 6. 인덱스와 작업을 다시 만든다

공식 PDF가 `data/pdfs/`에 있는지 확인합니다. 신규 설치라서 PDF가 없다면 `bash scripts/download_pdfs.sh`로 받습니다.

```bash
prod_compose run --rm --no-deps worker python -m scripts.build_index \
  --config configs/baseline.yaml --user admin

prod_compose run --rm --no-deps worker python -m scripts.ask \
  'MFC-L2800DW 토너 카트리지 교체 방법' --config configs/baseline.yaml --provider mock
```

로컬 모델은 처음 실행할 때 Hugging Face에서 모델을 내려받으므로 서버의 외부 통신과 저장 공간을 확보합니다.

성공 조건은 빌드가 `index_version=...`를 반환하고, 질문 실행이 `ERROR` 없이 검색 결과·답변·Trace를 저장하는 것입니다. Mock 확인 후에는 다음 명령의 모델 자리표시자를 실제 사용할 모델명으로 바꿔 OpenAI 답변을 한 건 생성하고 모델 권한과 API 연결도 확인합니다.

```bash
prod_compose run --rm --no-deps worker python -m scripts.ask \
  'MFC-L2800DW 토너 카트리지 교체 방법' --config configs/baseline.yaml \
  --provider openai --model '실제-사용할-모델명'
```

## 7. HTTPS를 시작하고 화면에서 검증한다

```bash
prod_compose up -d --no-build caddy
curl --fail --silent --show-error 'https://실제-Lab-도메인/health'
```

외부 이용자에게 접근을 개방하기 전에 운영자가 다음을 확인합니다.

1. 허용한 Google 계정으로 로그인할 수 있고, 허용하지 않은 계정은 거절됩니다.
2. PDF 두 개를 선택해 새 RAG 작업을 만들고 파싱·청킹·문서 임베딩을 순서대로 실행합니다.
3. 작업 상태가 `queued → running → done`으로 바뀌고 Worker 로그에 실패가 없습니다.
4. 답변 생성 후 출처·PDF 페이지·Trace를 열 수 있고 비교 작업도 만들 수 있습니다.
5. 대기 중인 작업을 취소하면 `cancelled`로 바뀝니다.
6. 실험 노트를 저장할 수 있고, 다른 탭에서 같은 노트를 수정하면 충돌을 표시하고 저장할 내용을 고를 수 있습니다.
7. API·Worker 컨테이너를 재생성해도 작업이 남습니다.

```bash
prod_compose up -d --no-build --force-recreate api worker
```

재생성 후 화면에서 저장한 작업과 답변을 다시 열어 확인합니다. 개인 OpenAI 키, 저장 프리셋, 개인 API 키, MCP 고정 결과는 새 DB에 다시 등록합니다. 이전 파이프라인의 모델도 실제 설정에 명시합니다.

## 8. 필요하면 MCP와 공식 제출을 다시 설정한다

MCP를 사용하면 다음 명령을 실행하고, API·Worker와 DB 경로가 같은지 확인합니다.

```bash
prod_compose build mcp
prod_compose up -d --no-build mcp
prod_compose exec -T mcp printenv RAG_DB_PATH RAG_ARTIFACT_DIR GIT_COMMIT_SHA
curl --fail --silent --show-error http://127.0.0.1:8504/health
```

기본 `scripts/Caddyfile`은 Lab 호스트만 공개합니다. MCP 전용 호스트를 공개하려면 HTTPS 프록시에서 그 호스트의 모든 경로를 8504 포트의 MCP 서비스로 전달해야 합니다. `/mcp`, `/connect`, OAuth 및 `/.well-known/` 경로가 모두 같은 MCP 서비스로 연결돼야 합니다. 새 작업 결과를 고정하고 연결을 승인한 뒤 외부 클라이언트에서 `search`와 `fetch`를 확인합니다.

공식 제출을 사용하면 제출용 모델·공식 PDF 두 개·공개 Base URL을 확인하고, 화면에서 공유 인덱스 구축, 채점용 OpenAI 키 저장, Runner 인증, 제출 확정을 다시 진행합니다. Portal에 등록할 40자리 SHA는 이번 `RAG_RELEASE_SHA`와 일치시킵니다. Portal의 Preflight가 성공한 뒤 평가를 시작합니다.

## 9. 적용 완료를 기록한다

릴리스 기록에 소스 SHA, Compose 프로젝트 이름, `RAG_RELEASE_ID`, DB 경로, 백업 위치, 검증 결과를 남깁니다. 다음 업데이트·재생성·중지 때도 같은 환경변수와 Compose 파일 두 개를 지정합니다. 기본 파일만 사용하면 이전 DB 경로가 선택됩니다.

큐에 등록한 작업이 계속 처리되고, API·Worker에 재시작 반복이나 `no such column` 오류가 없는지 확인한 뒤 운영을 시작합니다.

## 10. 실패하면 이전 배포로 복구한다

기존 운영 환경이 있었다면 새 프로젝트를 멈추고, 이전 코드·`.env`·Compose 구성으로 이전 프로젝트를 재개합니다. 새 DB는 새 코드로, 이전 DB는 이전 코드로만 엽니다.

```bash
prod_compose stop
git switch --detach "$RAG_PREVIOUS_SHA"
cp -p "$RAG_BACKUP_DIR/.env" .env

docker compose -p "$RAG_PREVIOUS_PROJECT" -f docker-compose.yml \
  --profile https --profile mcp up -d --no-build api worker caddy
```

이전 환경에서 MCP도 사용했다면 이전 Compose 구성으로 MCP도 재개합니다. 별도 override를 사용했다면 그것도 지정합니다. `/health`, 로그인, 저장한 작업을 확인하고 이전 운영을 재개합니다.

새 프로젝트는 별도 데이터 디렉터리와 Qdrant 볼륨을 사용하므로 일반적인 복구에서는 이전 저장소를 덮어쓸 필요가 없습니다. 새 환경에서 만든 작업은 이전 환경에 나타나지 않습니다. 조사에 사용할 새 환경의 저장소도 보존합니다. 이전 데이터를 변경했다면 모든 프로세스를 멈추고 백업과 그에 대응하는 Qdrant 볼륨으로 복원합니다. 이 절차에서는 `down -v`나 볼륨 삭제를 실행하지 않습니다.

첫 도입이라 이전 운영 환경이 없다면 새 프로젝트를 중지하고, 로그와 새 저장소를 보존한 상태에서 원인을 수정해 다시 검증합니다.

## 검증 범위

이 절차의 설정과 명령은 저장소의 Compose, Dockerfile, API·Worker·MCP 구현을 기준으로 작성했습니다. 문서 작성 환경에 Docker CLI가 없어 이미지 빌드와 Compose 기동은 운영 서버에서 반드시 확인해야 합니다. `up --wait`도 사용할 수 있지만 healthcheck가 없는 서비스는 실행 상태까지만 확인하므로, 위의 HTTP·DB·실제 작업 실행 검증을 함께 수행합니다. [Compose up 공식 명세](https://docs.docker.com/reference/cli/docker/compose/up/)

## 현재 관리형 서버의 적용 방식

현재 서비스는 Docker 대신 dev-server가 관리하는 프로세스로 실행합니다. Lab은 `brother-rag-lab.dev.crasnec.com`의 8502 포트, MCP는 `brother-rag-lab-mcp.dev.crasnec.com`의 8504 포트를 사용하며 Worker는 별도 백그라운드 프로세스입니다. 이전 분리 API와 검증용 `brother-rag-quality`·`brother-rag-documents` 앱 및 전용 Worker는 2026년 11월 25일 정리했습니다.

정리 후에는 현재 운영 릴리스와 최신 배포의 `backup-final`, 현재 배포·브라우저 검증 기록을 유지합니다. 이전 검증 서버·과거 감사 실행물·중복 테스트 DB·브라우저 캐시·크래시 덤프·이전 개발 저장소는 압축 보관 없이 삭제했습니다. 운영 DB·인덱스·사용자 인증 정보와 원본 PDF는 유지합니다.

배포 소스는 `artifacts/.releases/<40자리 SHA>`의 분리된 Git worktree에 고정합니다. 이 worktree에서 프런트엔드를 빌드하고 루트의 `.env`·Python 환경과 원본 PDF를 사용합니다. 운영 DB와 산출물은 `artifacts/prod-<날짜>-<SHA 앞 7자리>`에 함께 저장하고 API·Worker·MCP에 같은 절대 경로를 전달합니다. 이전 개발용 `artifacts/lab.sqlite3`와 루트의 `qdrant_local`은 운영 전환 검증 후 정리했습니다. 현재 운영의 DB·Qdrant 경로는 그대로 유지합니다.

일반 코드 업데이트는 현재 운영의 `RAG_DB_PATH`와 `RAG_ARTIFACT_DIR`를 그대로 사용합니다. 실행 중인 작업과 공식 평가가 없는지 확인하고 DB·암호화 키를 백업한 뒤 새 릴리스의 API·Worker·MCP로 교체합니다. 별칭 기능은 ORM의 `version_aliases` 테이블을 추가하며, 새 프로세스가 시작할 때 생성됩니다. 기존 문서·버전·요청·인증 정보는 변환하거나 초기화하지 않습니다. 배포 후 31개 실요청과 사용자 키 수가 유지되는지, 인증 없는 별칭 변경 요청이 거절되는지, Lab·MCP 상태와 제공 번들이 릴리스와 일치하는지 확인합니다. 외부 HTTPS 검사는 GitHub Actions의 별도 운영 검증 브랜치에서 수행합니다.

기존 항목 이름을 채울 때는 복제 DB에서 먼저 실행하고, 각 계정에서 보이는 카탈로그만 대상으로 `version_aliases.save`를 사용합니다. 이미 지정한 별칭은 그대로 보존하고, 없는 항목에는 카탈로그의 자동 이름을 저장합니다. 운영 적용 전후 이름표 수와 원본 요청·사용자 키 수를 배포 기록에 남깁니다. Trace 권한 검증에는 다른 계정의 개인 작업이 존재해도 공유 Trace가 조회되는지, 개인 Trace의 ID 지정 조회는 타인에게 비어 있는지 포함합니다.

### 기존 실요청과 사용자 인증 정보의 선별 이관

실요청 31개와 사용자 인증 정보의 이관은 완료했습니다. 당시 과거 저장소와 중간 백업은 2026년 11월 25일 사용자 요청에 따라 삭제했으며, 현재 운영 저장소와 최신 운영 백업을 보존합니다. 아래 명령은 다른 과거 이력을 추가 이관할 때의 절차입니다. `RAG_HISTORY_SOURCE_BACKUP`에는 별도로 보유한 이관 대상 백업의 절대 경로를 지정합니다.

병합에는 `scripts.migrate_submission_history`를 사용합니다. 기본 실행은 계획만 출력합니다. 선택한 종료된 공식 제출의 성공 요청 수를 명시하고, 복제 DB에서 이관·검증한 뒤 API·Worker·MCP를 중지하고 운영에 적용합니다.

```bash
.venv/bin/python -m scripts.migrate_submission_history \
  --source-backup "$RAG_HISTORY_SOURCE_BACKUP" \
  --target-db artifacts/prod-20261123-7a5df82/lab.sqlite3 \
  --submission-id sub_20261123093616_45283afb --expected-runs 31 \
  --report artifacts/.migrations/official-31/plan.json
```

`--apply --backup-dir <새 백업 경로>`를 추가하면 현재 DB와 암호화 키를 먼저 백업하고 하나의 DB 트랜잭션으로 병합합니다. 현재 존재하는 사용자 키는 우선하며, 과거 개인 OpenAI 키와 채점용 키는 기존 백업의 `.work-job-key`로 복호화한 뒤 현재 암호화 키로 다시 저장합니다. 개인 API 키의 해시·소유자·만료일과 Runner 인증 설정도 보존합니다. Google OAuth 계정은 이메일과 Google subject를 그대로 사용하며 `.env`의 로그인 설정을 유지합니다. 키 원문은 보고서나 로그에 기록하지 않습니다.

카탈로그 예제 실험, 임시 질의, 개인 작업·단계 결과, 버전 작업, MCP 고정 결과와 캐시는 가져오지 않습니다. 종료된 제출의 설정 스냅샷은 요청 출처 기록으로 보존하며, 원래 개인 작업과 활성 평가 잠금은 복원하지 않습니다. 요청에 연결된 인덱스·문서·Trace·산출물만 가져오고 원본 백업은 변경하지 않습니다.

운영 배포 때 만든 점검용 Mock 질의는 정확한 ID를 `--remove-smoke-run`에, 완료된 점검용 빌드 작업은 `--remove-build-job`에 각각 전달해 정리할 수 있습니다. 실제 요청이나 다른 사용자 작업을 가리키면 이관 전체를 롤백합니다. 현재 운영 데이터가 충돌하면 과거 이력으로 덮어쓰지 않고 중단하며, 같은 이관을 재실행해도 중복을 만들지 않습니다.

API·Worker·MCP에 사용하는 동일한 `RAG_DB_PATH`·`RAG_ARTIFACT_DIR`·`RAG_DATA_DIR`를 지정해 검증합니다.

```bash
.venv/bin/python -m scripts.verify_submission_history \
  --source-backup "$RAG_HISTORY_SOURCE_BACKUP" \
  --submission-id sub_20261123093616_45283afb --expected-runs 31 \
  --restore-vectors --report artifacts/.migrations/official-31/verification.json
```

이 검사는 모든 요청·Trace의 현재 API 조회, 산출물 바이트 일치, 저장된 벡터의 형태와 청크 참조, 사용자 키 복호화를 확인합니다. 벡터는 저장된 배열에서 복원하며 외부 임베딩·LLM을 호출하지 않습니다. 복제본의 임시 웹 서버에는 `tests/e2e/migrated-history.cjs`를 실행해 31개 답변이 실제 화면에 표시되는지도 확인합니다.

전환 전에 기존 앱 실행 정의, Worker 프로세스 식별자, 실행 SHA를 배포 기록에 저장합니다. 활성 제출과 대기·실행 중인 작업이 없는지 확인하고, 기존 쓰기 프로세스를 중지한 뒤 SQLite backup API와 자격 증명 파일 백업을 수행합니다. 새 릴리스는 먼저 별도 로컬 포트와 격리된 검증 DB에서 확인하고, 동일한 소스와 새 운영 DB로 관리형 앱과 Worker를 다시 시작합니다. 운영 앱의 로그인 검사를 우회하는 코드는 추가하지 않습니다.

적용 후에는 Lab·MCP 상태, 실제 제공되는 번들과 릴리스 번들의 SHA-256 일치, 인증 없는 데이터 접근 거절, OAuth 리디렉션, API·Worker·MCP의 공통 DB와 코드 SHA를 확인합니다. 배포 기록과 검증 결과는 `artifacts/.deployments/`에 남깁니다. 복구가 필요하면 새 프로세스를 중지하고 기록한 기존 앱 정의와 이전 DB 경로로 다시 시작합니다.

### 직접 입력 원문을 참조로 바꾸기 (`input_blobs`)

manual 파서·청커에 붙여 넣은 원문(문서 전체 JSON)은 이제 `input_blobs` 테이블에 SHA-256으로 한 번만 저장하고, 설정에는 `params.content_ref = {sha256, chars}`만 남깁니다. 새 프로세스가 시작할 때 테이블이 생성되고 새로 들어오는 설정은 자동으로 바뀝니다. 이전 DB에는 원문이 작업 큐·버전·단계 작업·인덱스·Trace 단계·제출·산출물마다 복사되어 있으므로, API·Worker·MCP를 멈추고 백업한 뒤 한 번 변환합니다.

```bash
RAG_DB_PATH=<운영 DB> .venv/bin/python -m scripts.migrate_manual_inputs --dry-run   # 바꿀 개수만 출력
RAG_DB_PATH=<운영 DB> .venv/bin/python -m scripts.migrate_manual_inputs             # 변환 (다시 실행하면 "바꿀 것이 없습니다")
```

변환은 모든 테이블의 텍스트 열과 JSON 산출물을 훑습니다. 원문 대신 참조로 계산되도록 바뀐 제출·실험·질의 실행의 설정 해시도 함께 다시 계산하고, 설정만으로 만든 인덱스는 새 설정 해시로도 재사용되게 빌드 키를 추가합니다. 저장 결과로 만든 인덱스(작업 시도 ID가 빌드 키에 들어감)는 그대로 둡니다. 2026-11-23 운영 스냅샷 복제본에서는 9개 원문(586만 자)을 옮기고 설정 226곳과 실행 해시 154건을 바꿨으며 약 8초가 걸렸습니다. 변환 후 PDF 목록 9KB, PDF 쪽 17KB, 인덱스 목록 5KB, 가장 큰 Trace 상세 21KB입니다.

## 2026-11-26 큐 복구와 화면 정리 적용

감독 워커의 자식 프로세스 재시작과 작업 잠금 기반 고아 복구 정책은 [worker-recovery.md](worker-recovery.md)에 정리했습니다. 단계별 화면, 결과 추가 조회, 용어 표시 제거는 [workbench-layout.md](workbench-layout.md)를 따릅니다. 이번 적용은 기존 운영 DB와 저장 결과를 그대로 사용하며 사용자의 지시에 따라 추가 DB 백업을 수행하지 않습니다.
