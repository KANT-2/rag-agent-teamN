# 에이전트 실험 규칙 (Claude Code · Codex 공통)

이 저장소의 RAG 실험은 에이전트가 실행하고, 결과는 **실험 기록**으로 저장소에 커밋해 공유한다.
사이트는 기록을 보여 주고, 서버에서 재현하고, 사람이 고정해 제출한다. 설계: [docs/agent-platform.md](docs/agent-platform.md)

## 실험 한 번의 순서

1. **출발점 확인**: 비교 기준이 될 기록을 찾는다.
   `python -m lab list --dataset <데이터셋>` → `python -m lab show <replay_id>`
2. **변경**: 설정만 바꾸면 `--set`(또는 새 config 파일), 코드를 바꾸면 `app/` 아래에 연산자로 추가한다
   (`app/operators/`, operator registry). 일회성 스크립트로 파이프라인을 우회하지 않는다. 우회한 결과는 재현할 수 없다.
3. **실행**: 반드시 `lab run`으로 실행한다.
   ```bash
   python -m lab run --config configs/baseline.yaml --dataset golden_500_dev_20261125 \
     --title "무엇을 바꿨는지 한 줄" --hypothesis "왜 좋아질 것이라 보는지" \
     --parent <기준 replay_id> [--set 경로=값 ...] [--no-generate] [--notes notes.md]
   ```
   결과는 `experiment-data/replay/<replay_id>.replay.json`에 생기고, 머리 지표가 JSON으로 출력된다.
4. **비교와 판단**: `python -m lab compare <기준> <새 기록>`. 결론은 `notes.md`에 쓴다.
   기록은 만든 뒤 고치지 않는다. 결론을 고치려면 새 기록을 만든다.
5. **공유**: `python -m lab push experiment-data/replay/<replay_id>.replay.json`
   replay와 참조하는 공유 자산만 커밋하고 현재 브랜치를 push한 뒤 서버에 동기화를 요청한다. 다른 변경은 커밋하지 않는다.
   코드를 바꿨다면 그 코드도 따로 커밋해서 push한다(기록에는 `code.diff`가 들어가지만, 제출하려면 커밋된 코드가 필요하다).

## 규칙

- **데이터셋**: 개발은 `*_dev_*`, 최종 확인만 `*_holdout_*`. holdout 결과를 보고 설정을 고르지 않는다.
- **비용**: 검색만 바꾼 실험은 `--no-generate`. 답변 생성이 필요한 실험만 LLM을 호출한다.
- **기준 기록**: 무엇과 비교했는지 남기도록 `--parent`를 지정한다.
- **제출 후보**: 제출할 기록은 코드 변경을 먼저 커밋하고 `--require-clean`으로 실행한다.
  서버 재현(`python -m lab reproduce <replay_id>`)이 `reproduced`가 되면 사람이 사이트에서 고정한다.
- **Git LFS**: `experiment-data/**` 전체(원본·파싱·청크·벡터·설정·질문·replay)는 LFS로 저장한다. [공유 자산 구조](docs/shared-assets.md)를 따른다. 처음 한 번 `git lfs install`.
- **커밋하지 않는 것**: API 키, `.env`, `artifacts/`, DB 파일. PDF 원본은 `experiment-data/original/` 안에서만 LFS로 공유한다.
- 실험 중간 산출물(로그, 임시 스크립트)은 `artifacts/` 아래에 두고 커밋하지 않는다. 남겨야 할 것은 `notes.md`에 요약한다.

## 환경

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
bash scripts/download_pdfs.sh
export OPENAI_API_KEY=...              # 생성·OpenAI 임베딩을 쓰는 실험
export RAG_LAB_URL=https://<실험실 주소>
# 보호된 서버 API를 CLI에서 쓸 때: 기존 Google 브라우저 세션 연결
python -m lab login
export RAG_LAB_SESSION_FILE=./artifacts/lab-browser-session.json
```

개인 실험실 API 키는 사용하지 않는다. `lab push`의 Git 커밋·push와 서버의 주기 동기화에는 별도 키가 필요 없다.
서버 API는 Google 로그인 세션을 검사하며, 커밋 SHA 자체는 인증 수단이 아니다.
CLI 세션은 기존 브라우저 세션이 만료되면 함께 만료되고, `artifacts/`의 0600 파일로만 보관한다.
제출 Runner 인증·채점 키와 개인 OpenAI 키는 별도다.

`lab run`과 `lab push`는 서버 없이도 동작한다. `RAG_LAB_URL`이 없으면 push 후 동기화 요청만 건너뛴다
(서버 Worker가 5분마다 저장소를 읽는다).

## 테스트

`.venv/bin/pytest -q tests/test_records.py tests/test_submission_selection.py` — 기록·동기화·재현·제출.
전체: `.venv/bin/pytest -q`.
