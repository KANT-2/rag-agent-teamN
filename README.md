# Brother RAG Research Lab

실험 결과를 공유하고 비교·재현·제출하는 팀 실험실입니다. 실험은 `python -m lab`으로 요청하고, 서버가 임베딩·검색·리랭킹·평가를 실행합니다. 사이트는 Git에 커밋된 결과를 읽습니다.

원본과 중간 산출물을 실행마다 복사하지 않습니다. `experiment-data/` 아래 공유 자산을 내용의 SHA-256으로 저장하고, replay가 각 자산의 ID를 참조합니다. 전체 데이터는 Git LFS로 관리합니다.

```text
experiment-data/
  original/     원본 PDF
  parse/        페이지별 파싱 본문·의미 블록
  chuck/        청크·계층·검색 표현
  vector/       벡터 행렬·청크 ID와 행 매핑
  settings/     단계별 실행 설정·프롬프트·코드 변경분
  question/     질문셋
  replay/       실행 참조(*.replay.json)·결과·단계별 입출력
```

실험 규칙: [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md). 구조와 실행 원리: [공유 자산](docs/shared-assets.md).

## 시작하기

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
git lfs install
git lfs pull
```

사이트는 Google로 로그인합니다. 결과 공유는 Git 커밋·push를 기준으로 처리하며 개인 실험실 API 키를 사용하지 않습니다. 로컬에서 새 문서를 처리하는 경우에는 `bash scripts/download_pdfs.sh`로 예제 PDF를 받습니다. 서버에서 실행할 때에는 서버의 원본 또는 공유 replay를 사용합니다.

```bash
export RAG_LAB_URL=https://<실험실 주소>
# 보호된 서버 API를 CLI로 쓸 때만 기존 브라우저 세션을 연결합니다.
python -m lab login
export RAG_LAB_SESSION_FILE=./artifacts/lab-browser-session.json

python -m lab list
python -m lab show <기준-replay-ID>

# 질문셋은 파일 경로, 공유 자산 ID 또는 기존 질문셋 이름으로 지정합니다.
python -m lab run --config configs/baseline.yaml \
  --dataset experiment-data/question/<질문셋-ID>.jsonl \
  --title "검색 후보 수 변경" --hypothesis "후보를 늘리면 정답 근거를 더 찾을 수 있다" \
  --parent <기준-replay-ID> --no-generate

# 출력된 경로를 그대로 사용합니다.
python -m lab verify experiment-data/replay/<새-ID>.replay.json
python -m lab push experiment-data/replay/<새-ID>.replay.json
python -m lab compare <기준-ID> <새-ID>
```

`lab login`은 기존 Google 로그인 브라우저에서 터미널의 연결 코드를 확인하고 한 번 승인하는 방식입니다. 쿠키를 복사하거나 새 API 키를 발급하지 않습니다. 서버별로 제한된 0600 파일을 `artifacts/`에 저장하며, 기존 세션이 만료되면 다시 로그인해야 합니다. 쿠키를 명령줄 인자나 환경변수 값으로 넣지 마세요. 서버는 Google 세션과 같은 출처를 검사하고, 공개된 커밋 SHA로 API 권한을 주지 않습니다.

`lab push`는 서버 로그인 없이도 Git 공유를 끝냅니다. 즉시 동기화를 요청하지 못하면 Worker가 원격 저장소를 주기적으로 확인합니다. 서버는 실제 원격 브랜치에 포함된 커밋과 결과 내용을 확인합니다. Git 작성자와 동기화 요청자를 실제 푸시한 사람으로 추정하지 않으며, 검증된 이벤트가 없으면 푸시한 사람은 확인 불가로 표시합니다.

`RAG_LAB_URL`을 설정하면 서버 실행이 기본입니다. `--local`로 로컬 실행을 선택할 수 있습니다. 생성이나 OpenAI 임베딩이 필요한 실험은 요청에 사용할 `OPENAI_API_KEY`를 설정합니다. 검색만 평가하는 실험은 `--no-generate`를 사용합니다.

공유된 산출물을 재사용하는 서버 실행:

```bash
python -m lab run --replay experiment-data/replay/<ID>.replay.json
python -m lab reproduce <ID>
```

서버는 저장된 청크·벡터를 벡터 DB 캐시에 복원해 사용합니다. 같은 자산은 다시 문서 임베딩하지 않습니다. 재현은 기록 코드와 실행 코드의 일치도 확인합니다. 제출에 사용한 벡터 캐시는 평가 종료 후에도 제거하지 않습니다.

## 사이트에서 확인하기

- **실험 결과:** 제목이나 질문셋으로 찾고 두 실험을 골라 비교합니다.
- **파싱·청킹:** 설정과 실제 페이지·청크·원본 PDF를 읽습니다.
- **문항·검색 결과:** 질문과 검색 순위를 고르고 실제 근거 본문으로 이동합니다.
- **단계별 입출력:** 실행 하나를 선택해 입력·출력·설정을 전환합니다.
- **재현·제출:** 서버 검증 이력을 보고 제출 후보로 고정합니다.
- **제출 설정:** 후보·채점 키·Portal 인증·제출 잠금을 관리합니다.

`Hit@5`, `MRR@10` 등 지표 설명은 마우스·키보드·터치로 열 수 있는 툴팁에 있습니다. 긴 관찰 기록과 실행 설정은 별도 창에서 읽습니다.

## 서버 개발과 검사

`.env.example`을 참고해 서버 환경을 설정합니다. API 키, `.env`, DB, `artifacts/`는 커밋하지 않습니다.

```bash
npm ci
npm run build
.venv/bin/python -m uvicorn app.api.main:app --host 0.0.0.0 --port 8502
.venv/bin/python -m app.workers.worker

.venv/bin/pytest -q tests/test_replays.py tests/test_records.py tests/test_submission_selection.py
.venv/bin/pytest -q -m integration tests/test_server_records_http.py
```
