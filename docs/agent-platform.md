# 에이전트 실험 플랫폼

2026-11-27 방향 전환. 사람이 웹 화면에서 단계를 눌러 실험하던 구조를 걷어내고,
**Claude Code / Codex가 실험하고, 사이트는 결과를 공유·재현·고정·제출하는 곳**으로 바꾼다.

```
실험(에이전트, 로컬) → 공유(git commit/push) → 재현(서버 재실행) → 고정(웹) → 제출(제출 서버 → Portal)
```

## 결정 사항

| 항목 | 결정 |
|---|---|
| 기존 실험 화면 | 제거한다. 단계별 RAG 작업, PDF·청킹·임베딩·검색 목록, 새 실험 마법사, 학습 투어. 각 단계 결과는 실험 기록의 JSONL로 남긴다. |
| 재현 | 서버 Worker가 같은 커밋·설정·데이터셋으로 다시 실행하고 지표를 비교한다. |
| 공유 | 기록 디렉터리(설정·코드 diff·JSONL)를 팀 git 저장소의 `records/<record_id>/`에 커밋하고 push한다. 색인 산출물(`index/**`)과 단계 Trace(`stages/**`)는 Git LFS (GitHub 일반 파일 100MB 제한). 서버는 모든 원격 브랜치를 읽는다. 설명서 원문은 공개 자료라 저장소에 넣어도 된다. |
| 에이전트 연결 | `python -m lab` CLI. 서버 조회·재현 요청은 개인 키(`rlab_…`) HTTP API. |
| 기존 데이터 | 운영 DB의 실험·작업·제출, `artifacts/.experiments/*`, `docs/data/*`를 모두 실험 기록으로 옮긴다. |

## 실험 기록 (record)

실험 하나 = 디렉터리 하나. 저장소의 `records/<record_id>/`에 만들고 커밋한다.
만든 뒤에는 바꾸지 않는다. 다시 하려면 `parent`를 지정한 새 기록을 만든다.
서버는 같은 `record_id`에 다른 `record.json`이 올라오면 받지 않고 동기화 문제로 보고한다.

```text
<record_id>/
  record.json            # 매니페스트 (아래)
  config.yaml            # PipelineConfig 원문 — config_hash 의 근거
  dataset.jsonl          # 사용한 평가 문항 원문 (서버에 같은 파일이 없어도 재현 가능)
  code.diff              # 커밋 이후 작업 트리 변경 (없으면 생략)
  results.jsonl          # 문항 × 반복 1행: 검색 지표, 답변, 검증, 지연, 비용
  stages/<stage>.jsonl   # 온라인 단계 1행 = 문항 1회의 그 단계 (입력·출력·설정·시간·캐시)
  index/parsing.jsonl    # 오프라인 단계: 페이지 1행
  index/chunks.jsonl     #               청크 1행
  index/vectors.npy      #               청크 순서대로의 벡터 (float32)
  notes.md               # 에이전트의 가설·관찰·결론 (자유 형식)
```

`record.json`:

```jsonc
{
  "schema": "brother-lab/record@1",
  "record_id": "rec_20261127T031500_9f2c41aa",
  "title": "wide rerank top-100 + first-stage rank fusion",
  "created_at": "2026-11-27T03:15:00+00:00",
  "author": "crasnec",                       // 실험을 요청한 사람
  "parent": "rec_…",                         // 기준 기록 (선택)
  "hypothesis": "…", "conclusion": "…",
  "code": {"commit": "<40자리>", "branch": "…", "dirty": true, "diff_sha256": "…"},
  "config_hash": "…",
  "dataset": {"name": "golden_500_dev_20261125", "version": "dv_…", "cases": 250},
  "documents": [{"file": "inkjet_dcpt830dw.pdf", "sha256": "…"}],
  "index": {"index_version": "…", "chunks": 4210, "dim": 1536},
  "generate": true, "repeats": 1,
  "environment": {"python": "3.14.0", "requirements_sha256": "…"},
  "metrics": { /* metrics.aggregate 결과 */ },
  "files": {"results.jsonl": {"sha256": "…", "bytes": 123, "rows": 250}, "…": {}},
  "reproduce": ["python", "-m", "lab", "run", "--replay", "."]
}
```

- 서버는 동기화할 때 `files`의 모든 파일을 커밋에서 읽어 SHA-256과 크기를 검사한다. LFS 포인터는 oid가 내용의 SHA-256이므로 내려받지 않고 검사한다.
- 기록의 작성자는 `record.json`을 추가한 커밋의 작성자 이메일이다.
- 공유자는 `lab push` 뒤 동기화를 요청한 개인 API 키의 계정으로 기록한다. 공유 커밋·브랜치에서 해당 기록을 확인한 뒤 `shared_by`, `shared_at`, `shared_commit`을 저장한다. 일반 git push 후 Worker 동기화만 한 경우 공유자는 미확인으로 두며, 커밋 작성자와 구분한다. 에이전트 종류·모델은 기록하지 않는다.
- PDF 파일, API 키, DB 파일은 넣지 않는다. 문서는 `documents[].sha256`으로 서버의 PDF와 맞춘다.

## CLI (`python -m lab`)

| 명령 | 역할 |
|---|---|
| `lab run --config C --dataset D --title T [--parent ID] [--set k=v] [--no-generate]` | `RAG_LAB_URL`이 있으면 서버에 전체 실험을 요청하고 완료된 기록을 로컬 `records/`로 받는다. `--server`로 명시할 수 있고, `--local`은 로컬 실행이다. |
| `lab run --replay <기록 경로>` | 기록의 설정·데이터셋으로 다시 실행한다 (서버 재현이 쓰는 명령). |
| `lab verify <기록 경로>` | 매니페스트와 파일 해시를 검사한다. |
| `lab push <기록 경로>` | 기록 디렉터리만 커밋하고(다른 변경은 건드리지 않는다) 현재 브랜치를 push한 뒤 서버에 동기화를 요청한다. |
| `lab sync` | 서버가 저장소의 새 기록을 읽게 한다 (그냥 `git push` 했을 때). Worker도 5분마다 읽는다. |
| `lab list`, `lab show ID`, `lab rows ID PATH`, `lab compare A B` | 서버의 기록 조회와 비교. 다른 팀원의 결과를 출발점으로 삼을 때 쓴다. 다른 팀원의 기록 파일은 `git fetch`로 받아 그대로 읽어도 된다. |
| `lab reproduce ID` | 서버 재현 요청. |

서버 주소와 키는 `RAG_LAB_URL`, `RAG_LAB_API_KEY` 환경변수로 받는다. `lab run`과 `lab push`는 서버 없이도 동작한다.
Claude Code와 Codex가 같은 절차를 따르도록 `AGENTS.md`와 `CLAUDE.md`에 같은 실험 규칙을 둔다.

## 서버

| 경로 | 역할 |
|---|---|
| `POST /api/records/run` | 설정·데이터셋·제목·가설로 전체 서버 실험 등록. 개인 키 또는 로그인 계정으로 인증 |
| `GET /api/records/runs/{job_id}` | 요청자의 실험 진행·완료 지표 조회 |
| `GET /api/records/runs/{job_id}/files/{path}` | 요청자만 완료된 기록 파일을 내려받는다. 커밋 전 결과는 사이트 기록 목록에 넣지 않는다 |
| `POST /api/records/sync`, `GET /api/records/sync` | 저장소의 모든 원격 브랜치에서 새 기록을 읽는다 / 마지막 동기화 결과 |
| `GET /api/records`, `GET /api/records/{id}` | 커밋된 기록 목록(데이터셋·작성자·브랜치·상태 필터), 상세 |
| `GET /api/records/{id}/rows?path&offset&limit` | JSONL 행 단위 조회 |
| `GET /api/records/{id}/vectors?path&offset&limit` | 커밋된 NumPy 벡터의 차원·자료형과 행 단위 조회 |
| `GET /api/records/{id}/files/{path}` | 파일 내려받기 (LFS 파일은 서버에 git-lfs 필요) |
| `GET /api/records/compare?a&b` | 설정 차이, 지표 차이, 문항별 변화 |
| `POST /api/records/{id}/reproduce` | 재현 작업 등록 |
| `POST /api/records/{id}/pin` | 제출 후보로 고정 |

서버 설정: `RAG_RECORD_GIT_REMOTE`(팀 저장소 주소, 없으면 서버 checkout의 origin), `RAG_RECORD_SYNC_SECONDS`(기본 300).
서버 실험은 기존 파이프라인과 Worker로 실행한다. 문서 처리·파싱·청킹·임베딩·검색·리랭킹의 설정·입력·출력·시간·오류를 함께 내보낸다. 직접 입력 원문은 `inputs/`에 포함하므로 다른 DB에서도 재현할 수 있다. 서버 실행에는 서버에 배포된 연산자를 사용하며, 새 연산자는 서버 코드에 먼저 반영해야 한다.
저장소는 `artifacts/record_store/repo.git` bare 미러로 받고, 찾은 기록마다 `refs/records/<id>`를 걸어 브랜치가 지워져도 남긴다.

### 재현

Worker가 `git worktree`로 기록의 커밋을 꺼내고 `code.diff`를 적용한 뒤, 그 코드로
`python -m lab run --replay`를 실행한다. 서버의 PDF는 SHA-256이 같아야 한다.

- 검색 지표와 문항별 검색 결과(청크 ID 순서)는 정확히 같아야 한다.
- 생성 답변 지표는 LLM 비결정성 때문에 허용 오차 안이면 통과로 본다. 기록에 오차를 남긴다.
- 결과: `reproduced` / `diverged` / `failed`. 재현 실행 자체도 서버 기록(source=server) 하나로 남고 원 기록에 연결된다. 서버는 저장소에 쓰지 않는다.

### 고정과 제출

- 고정은 `reproduced` 기록에만 허용한다. 예외로 고정하려면 사유를 남긴다.
- 제출은 고정 기록 그대로 실행한다. 커밋·diff·설정·인덱스(기록의 청크·벡터)를 쓰고 다시 임베딩하지 않는다.
  제출 서버는 그 커밋의 worktree에서 `GET /health`, `POST /agent/invoke`를 제공한다.
  이후 Preflight → Portal 평가 → 평가 종료는 기존 제출 흐름을 따른다.

## 웹 화면

| 화면 | 내용 |
|---|---|
| 홈 | 실험 → 공유 → 재현 → 고정 → 제출 흐름. 최근 기록과 진행 중인 재현·제출 |
| 기록 | 목록과 데이터셋별 리더보드 |
| 기록 상세 | 개요(가설·결론·지표), 설정, 문항별 결과, 단계 JSONL, 코드 diff, 재현 이력 |
| 비교 | 두 기록의 설정 차이, 지표 차이, 바뀐 문항 |
| 제출 | 고정 기록 → 제출 서버 → Preflight → 평가 종료 |
| 설정 | 개인 키 발급, 에이전트 연결 안내 |

사람은 결과를 보고, 고정하고, 제출을 확정한다. 실험 실행 버튼은 두지 않는다.

## 단계

1. 기록 형식, `lab` CLI(run·verify·push·sync·list·show), git 동기화와 조회 API
2. 서버 재현 Worker
3. 새 웹 화면, 기존 실험 화면과 관련 백엔드 제거
4. 고정 → 제출 서버
5. 기존 데이터 전체 이전
6. `AGENTS.md`/`CLAUDE.md` 실험 규칙, README 정리

## 기존 데이터 이전 (`scripts/migrate_to_records.py`)

```bash
python -m scripts.migrate_to_records --db <운영 lab.sqlite3> --out records --root .
```

원본 DB는 읽기 전용(`RAG_DB_READONLY=1`, SQLite `mode=ro`)으로 열어 운영 중인 DB에 쓰지 않는다.
기록 ID는 원래 생성 시각과 원본 ID로 정해서, 다시 실행하면 이미 만든 기록은 건너뛰고 중단된 기록(`record.json` 없음)만 다시 만든다.

| 원본 | 기록 |
|---|---|
| 웹 실험 (문항 결과 있음) | 평가 기록: `results.jsonl`, `stages/*.jsonl`, `index/*`, `dataset.jsonl`, 실험 메모. `parent`는 기준 실험의 기록 ID. 지금 registry에 없는 연산자를 쓴 설정은 원문 그대로 두고 `source.config_not_loadable`에 이유를 남긴다 (재현 불가) |
| 스크립트로 올린 실험 (요약·산출물만) | 첨부 기록: `experiment.json`, `config.yaml`, `files/*`, 요약 수치는 `metrics` |
| 단계별 작업 | 첨부 기록: `work.json`, `outputs.jsonl`, `stages.jsonl` |
| 데이터 화면 실행 (`lab_runs`) | 첨부 기록: `lab_run.json` |
| 공식 제출 | 첨부 기록: 제출 설정, 요청별 결과·단계 Trace, 당시 저장된 색인 파일 |
| 과거 실험 시도·개별 질의 | 첨부 기록: 실행 정보, 원본 답변, 단계 Trace. 현재 평가 기록·제출에 포함된 실행은 중복 생성하지 않는다 |
| 연구 메타데이터 | 첨부 기록: 실험·메모 수정 이력·직접 입력 원문·실행 및 버전 정보. 인증 정보·키·캐시는 제외한다 |
| `artifacts/.experiments/<폴더>` | 첨부 기록: 텍스트 파일. DB·이미지·바이너리, 폴더 안의 저장소 코드 사본(`app/` 등)은 `source.not_copied`에 목록만 |
| `docs/data/<파일>` | 첨부 기록 파일 하나 |

DB 이력만 옮길 때는 `--only experiments,works,lab_runs,submissions,runs,catalog`를 사용한다.
원본 DB와 제출 상태는 보존하며, 새 인덱스 빌드·임베딩·답변 생성 없이 저장된 결과만 내보낸다.

## 구현 상태와 남은 일

- **구현 완료**: 기록 형식·`lab` CLI·git 동기화·서버 재현·새 웹 화면·고정 기록 제출과 이전 스크립트가 있다. 이전 실험 화면과 관련 백엔드는 제거했다.
- **MCP**: 연결 화면·서버·고정 결과 및 OAuth 모델·Compose 서비스를 제거했다. 이전 DB의 관련 테이블은 읽지 않는다. 필요할 때 실험 기록을 읽는 MCP 도구를 새로 설계한다.
- **운영 데이터 이전**: 이전 스크립트의 시험 실행만 완료했다. 운영 DB·산출물의 실제 이전과 기록 커밋은 사람이 진행한다. 배포는 [운영 적용 절차](production-rollout.md)를 따른다.
- **브라우저 검증**: 이전 화면용 E2E는 제거했다. 새 화면은 단위·API 테스트와 기준 스크린샷으로 검증하며, 정리 후 스크린샷 비교와 새 흐름의 자동 E2E 보강은 남아 있다. 현재 Codex 실행 환경은 서버 포트 바인딩과 Chromium 실행을 허용하지 않아 재촬영을 완료하지 못했다.
