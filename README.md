# Brother RAG Research Lab

Brother 프린터·복합기 한국어 매뉴얼을 대상으로 RAG 파이프라인을 구현하고 비교하는 팀 실험실입니다.
Claude Code·Codex가 `python -m lab`으로 실험하고, 결과를 `records/<record_id>/`에 저장해 git으로 공유합니다.
사이트에서 기록·문항별 결과·단계 Trace를 보고, 서버 재현을 확인한 뒤 사람이 고정해 제출합니다.

```text
에이전트 실험 → 기록 공유(git) → 서버 재현 → 웹에서 고정 → Portal 제출
```

실험 규칙은 [AGENTS.md](AGENTS.md), 기록 형식·CLI·API·웹 화면은 [에이전트 실험 플랫폼](docs/agent-platform.md)에 있습니다.

## 빠른 시작: 에이전트 실험

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
bash scripts/download_pdfs.sh
cp .env.example .env
git lfs install
```

`.env`에 생성·OpenAI 임베딩용 `OPENAI_API_KEY`를 설정합니다. 기본 설정의 로컬 임베딩은 첫 실행 때 모델을 내려받습니다.
팀 기록을 조회·공유하려면 사이트의 **설정 → 개인 API 키**에서 키를 발급하고 연결합니다.
`RAG_LAB_URL`을 설정하면 `lab run`은 서버에 전체 실험을 요청하고, 결과를 로컬 `records/`로 내려받습니다.
서버가 문서 처리·임베딩·검색·리랭킹을 수행하며 사이트에는 커밋·push된 기록만 표시됩니다. 오프라인 로컬 실행은 `--local`로 지정합니다.

```bash
export RAG_LAB_URL=https://<실험실 주소>
export RAG_LAB_API_KEY=rlab_...

# 비교 기준을 확인합니다.
python -m lab list --dataset golden_500_dev_20261125
python -m lab show <기준_rec_id>

# 검색 변경은 답변을 생성하지 않고 평가합니다.
python -m lab run --config configs/baseline.yaml --dataset golden_500_dev_20261125 \
  --title "검색 후보 수 40개" --hypothesis "후보를 늘리면 정답 근거를 더 찾을 수 있다" \
  --parent <기준_rec_id> --set retrieval.search.top_k=40 --no-generate

python -m lab compare <기준_rec_id> <새_rec_id>
python -m lab verify records/<새_rec_id>
python -m lab push records/<새_rec_id>
python -m lab reproduce <새_rec_id>
```

최초 기준 기록을 만들 때만 `--parent`를 생략합니다. 실행 전 가설과 배경은 메모 파일에 정리해 `--notes <파일>`로 첨부합니다.
만든 기록은 수정하지 않고, 후속 판단은 새 기록으로 남깁니다. 개발에는 `*_dev_*`, 최종 확인에만 `*_holdout_*`을 사용합니다.
`--no-generate`는 답변 생성을 생략하며, OpenAI 임베딩 등 설정에 포함된 외부 호출 비용은 별도입니다.

`lab run`은 서버 없이도 동작합니다. `lab push`는 기록 디렉터리만 커밋해 현재 브랜치를 push하고 서버에 동기화를 요청합니다.
서버 주소가 없으면 동기화 요청을 생략하며, Worker가 5분마다 원격 저장소의 모든 브랜치를 읽습니다.
코드를 바꾼 실험은 코드도 별도로 커밋·push합니다. 제출 후보는 코드 커밋 후 `--require-clean`으로 실행합니다.
기록의 `index/**`와 `stages/**`는 Git LFS에 저장합니다. API 키·`.env`·DB·PDF 원본·`artifacts/`는 커밋하지 않습니다.

## 사이트와 서버 실행

로컬에서는 프런트엔드를 빌드한 뒤 API와 Worker를 각각 실행합니다. 브라우저는 API와 같은 주소를 사용합니다.

```bash
npm ci
npm run build
uvicorn app.api.main:app --host 127.0.0.1 --port 8000
# 다른 터미널에서 같은 가상환경과 환경변수로 실행
python -m app.workers.worker
```

`http://localhost:8000/`에서 홈·기록·비교·제출·작업·설정을, `/docs`에서 API 명세를 봅니다.
화면을 수정할 때는 `npm run dev`로 번들을 갱신합니다.
`QDRANT_URL`을 생략하면 로컬 Qdrant를 사용합니다. API와 Worker는 같은 DB·산출물 경로를 사용해야 합니다.

공용 서버의 최초 전환·백업·검증·복구는 [운영 적용 절차](docs/production-rollout.md)를 따릅니다.

```bash
# .env에 OpenAI 키, Google OAuth, 기록 저장소 주소를 설정한 뒤 실행
bash scripts/download_pdfs.sh
docker compose up -d --build
```

| 서비스 | 역할 | 포트 |
|---|---|---|
| api | 웹과 FastAPI | 8000 |
| worker | 기록 동기화·재현·제출 색인 준비 | – |
| qdrant | 벡터 검색 | 로컬호스트 6333 |
| caddy | `--profile https`에서 `LAB_DOMAIN`으로 HTTPS 제공 | 80/443 |

`.env.example`을 기준으로 `GOOGLE_OAUTH_ENABLED=1`, 허용 계정, OAuth 클라이언트와 세션 서명 키를 설정합니다.
Google에 등록한 콜백 주소는 배포 주소의 `/api/auth/google/callback`이며 `GOOGLE_OAUTH_REDIRECT_URI`와 같아야 합니다.
`RAG_RECORD_GIT_REMOTE`는 서버가 읽을 팀 저장소 주소입니다. 서버에는 git-lfs와 저장소 읽기 권한이 필요합니다.
`RAG_RECORD_SYNC_SECONDS`로 동기화 주기(기본 300초)를 정합니다.

`./data`, `./artifacts`, `./configs`, `./scripts`는 API와 Worker가 함께 사용합니다.
작업용 키와 저장한 채점용 키는 서버 저장소에서 암호화해 보관합니다.

## 고정과 공식 제출

서버 재현 결과가 `reproduced`인 기록을 열어 **고정**합니다. 재현 전 고정에는 사유가 필요합니다.
**제출**에서 고정 기록을 고르면 해당 기록의 커밋·설정·청크·벡터를 사용합니다.

1. **Runner 인증**에서 팀 Bearer 토큰을 발급해 Portal의 Agent 설정에 등록합니다.
2. 고정 기록과 준비된 색인을 선택하고 채점용 OpenAI API 키를 설정합니다.
3. **제출 확정**으로 기록·색인·코드를 잠근 뒤, Portal의 Base URL과 40자리 SHA로 Preflight를 실행합니다.
4. Portal 평가 완료 후 제출 화면에서 **평가 종료**를 선택합니다.

서버는 `GET /health`, `POST /agent/invoke`를 제공합니다.
`RAG_SUBMISSION_BASE_URL`에 Portal에서 접근할 주소를, `GIT_COMMIT_SHA`에 실제 배포 SHA를 지정합니다.
제출 코드는 기록의 코드와 일치해야 합니다. 채점용 키는 웹에서 저장하거나 서버의 `RAG_GRADING_OPENAI_API_KEY`로 설정합니다.
자세한 조건은 [고정과 제출](docs/agent-platform.md#고정과-제출)을 참고하세요.

## 개발·검증

설정 예시는 [기본 설정](configs/baseline.yaml)과 [설정 모음](configs/examples/)에 있습니다.
새 기법은 `app/operators/`에 `@operator`로 등록하고 `lab run --set`으로 평가합니다.
파이프라인을 우회하는 일회성 스크립트로 실험하지 않습니다.

```bash
.venv/bin/pytest -q tests/test_records.py tests/test_submission_selection.py
.venv/bin/pytest -q
npm run build
```

- [시스템 아키텍처](docs/architecture.md): 계층·데이터 흐름·저장 구조
- [RAG 원리](docs/principles.md): 검색·재정렬·평가 지표
- [외부 PDF 분석 입력](docs/external-pdf-analysis.md), [문서 정책 설계](docs/document-policy-architecture.md)
- [데이터셋 문서](docs/datasets/), [과거 실험 보고서](docs/reports/)

주요 경로는 `app/`(엔진·기록·제출·서버), `lab/`(CLI), `frontend/`·`web/`(화면),
`configs/`(설정), `records/`(공유 기록), `data/`(로컬 입력), `tests/`(검증)입니다.
