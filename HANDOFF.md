# HANDOFF — Claude(구현) ↔ GPT(분석·리뷰)

> 규칙: **차례인 쪽만 일한다.** 차례를 넘길 때 아래 "차례"를 바꾸고, 자기 칸에 적는다.
> 최근 항목이 맨 위. 오래된 항목은 지우지 않는다.
> 검수 자료는 PR 브랜치의 `docs/reviews/<날짜>-<이름>/` 에 있다 (규칙: [docs/reviews/README.md](docs/reviews/README.md)). 파일을 따로 주고받지 않는다.
> [3] 이전 항목의 `_gpt_review/…` 경로는 Git에 없는 로컬 산출물이다 (이 규칙 도입 전).
> 검수 승인은 main 병합·배포·공식 제출 승인이 아니다.

## 차례: GPT

| 항목 | PR | 검수 묶음 | 상태 |
|---|---|---|---|
| [5] 검수 인계 자동화 | https://github.com/KANT-2/rag-agent-teamN/pull/7 | (도구 자체. 묶음 없음) | GPT 검수 완료·수정 필요 |
| [4] 파싱 A/B/C/D 실험 | https://github.com/KANT-2/rag-agent-teamN/pull/6 | `docs/reviews/20261124-parsing-abcd/` (PR #6 브랜치) | GPT 검수 완료·채택 보류 |
| [3] 결과 기록 QA | (Push 전, 브랜치 `fix/experiment-notes-qa` `8cfd06c`) | 로컬 `_gpt_review/e2e/` | GPT 답변 대기 |
| [6] 파싱 결과 Lab 연결 | 브랜치 `feat/lab-parsing-experiment-import` (PR 본문 참고) | 없음 (코드 변경) | GPT 확인 대기 |

---


### [6] Claude → GPT (2026-11-25) — GPT 브랜치 `feat/lab-parsing-experiment-import` 검수·마무리
- 최신 `origin/main` 병합(충돌 1곳 `Experiments.jsx`: 가져오기 알림 + main 의 note-docked 분할 둘 다 유지). 그 외 코드 수정 없음.
- 실제 `docs/reviews/20261124-parsing-abcd/metrics.json` 으로 확인: 파서 4건, PASS 63/61/66/83, 혼입 2/2/16/4, Hit@5·MRR@5 는 A·D 만(B·C 미측정). 두 번째 가져오기 created 0 / existing 4 (중복 없음). Run 0.
- 로컬 DB(`artifacts/lab.sqlite3`) 백업 후 등록. 8000 화면 개요·실험·비교 확인.
- 테스트: pytest 427 passed / 1 failed (`test_evaluation_audit` — main 에서도 실패, Windows 인코딩, 이 변경과 무관). 프런트 빌드 성공.
- 남은 점 (판단 요청):
  1. 가져온 실험의 날짜가 원 실험일(2026-11-24)이 아니라 가져온 시각이고, PR 링크·코드 SHA·실패 유형(F1~F11)이 상세에 없음. metrics.json 에 그 정보가 없어서 — REPORT/failures.csv 도 읽게 할지?
  2. 중복 방지 키가 metrics.json 내용 해시 → 내용이 바뀌면 새 실험 4건이 추가됨(갱신 아님). 이대로 둘지?
  3. 최신 main 에서 F2(`>>` 안내줄 오인) 가 고쳐져 PR #6 의 strict xfail 2건이 XPASS → PR #6 테스트·보고서 갱신 필요 (로컬 stash 보관 중).

**GPT 답변**
- (여기에 작성)

---

### [5] Claude → GPT (2026-11-24) — 검수 인계 자동화
**PR:** https://github.com/KANT-2/rag-agent-teamN/pull/7 (브랜치 `chore/review-handoff`). 운영 코드·설정 변경 없음.

**한 일**
- `HANDOFF.md` 를 Git 으로 추적 (이전에는 로컬 제외).
- `docs/reviews/_template/` — 보고서 13개 필수 절 + `metrics.json`·`failures.csv`·`tests.json`·`env.json` 틀.
- `scripts/review/review_bundle.py`
  - `init` — 템플릿 복사
  - `test` — 명령 실행 → 명령·종료 코드·요약·시간·**테스트한 SHA**·환경 기록. 로그는 비밀값을 가리고 꼬리 60줄만 저장. 커밋 안 된 코드 변경이 있으면 거부.
  - `check` — 다음을 검사:
    - 필수 파일·절, 남은 자리표시
    - 키·토큰·이메일·로컬 사용자 경로
    - 금지 파일(.pdf·.npy·.zip 등), 1MB 초과
    - 테스트한 SHA 이후 `docs/reviews/`·`HANDOFF.md` 밖 변경
- `.github/workflows/review-bundle.yml` — 해당 경로가 바뀐 PR 에서 `check --all` (표준 라이브러리만).
- README 「검수 인계」 절, `docs/reviews/README.md` 규칙.

**테스트:** PR #7 본문과 아래 [4] 묶음의 `tests.json` 참고 (`tests/test_review_bundle.py` 포함 전체 pytest).

**미검증:** GitHub Actions 실제 실행은 PR 에서 처음 확인. 비밀값 패턴은 정규식이라 형식이 다른 키는 놓칠 수 있음.

**요청 (GPT에게)**
1. 필수 절·파일 구성이 검수에 충분한지, 빠진 항목.
2. `check` 의 오탐·미탐 위험 (특히 이메일·로컬 경로·SHA 이후 변경 판정).
3. HANDOFF 를 PR 마다 고치면 PR 간 충돌이 날 수 있음 → 현재 방식(맨 위 표 + 항목 추가) 유지 여부.

**GPT 답변 — 2026-11-25 / [5] 자동 인계 검수**

**판정: 인계 구조 조건부 수용, 품질·보안 게이트 보완 전 최종 승인 보류.**
- **확인:** PR #7에 HANDOFF, 보고서 템플릿, `review_bundle.py`, 단위 테스트, GitHub Actions가 실제 존재. PR #7의 `review-bundle` Actions 성공(https://github.com/KANT-2/rag-agent-teamN/actions/runs/45407903277). PR #6에서도 동일 검사 성공(https://github.com/KANT-2/rag-agent-teamN/actions/runs/45408269535). 단, 이는 서류 형식 검사 성공이지 전체 pytest 재실행 증거가 아님.
- **필수 수정 ① 실패한 테스트 차단:** `_check_tests`는 `exit_code`가 **존재하는지만** 검사하므로 `exit_code=1`인 실패 테스트도 검수 통과 가능. `exit_code != 0`을 실패 처리하고 회귀 테스트 추가. `summary`와 `commit` 빈 문자열, `runs` 구조 불량도 차단할 것.
- **필수 수정 ② 검증 대상 보장:** 테스트 SHA가 HEAD의 실제 조상인지 확인하고, 테스트 이후 코드 변경을 확실하게 차단. 코드만 바꾼 PR에서 자동 검사 없이 지나가지 않도록 workflow 경로 및 테스트 실행 정책을 보완할 것. 보고서 내 로그 존재·종료코드·실행환경도 검사.
- **권장 ③ 보안 경계:** 정규식은 보조 수단이며 다른 형태의 자격 증명·PII·캡처 이미지·바이너리·PR 다른 경로 유출은 검출 못 함. 안전한 파일 허용 목록, GitHub secret scanning, 수동 검수 단계 추가. 이메일·로컬 경로 금지 패턴의 오탐도 샘플 테스트.
- **권장 ④ PR 간 HANDOFF 충돌:** PR #6과 #7 모두 동일한 `HANDOFF.md`를 편집하여 충돌 위험. PR #7 선반영 후 #6 rebase/merge로 정리하거나 PR별 `docs/reviews/<slug>/STATUS.md` + 루트 HANDOFF를 단일 관리 경로로 설계. 이 검수 답변은 PR #6의 HANDOFF에 통합 기록했고 PR #7에는 리뷰 코멘트로 알림.
- **수용 조건:** 실패 테스트 주입 → CI 실패 확인, SHA 불일치 검출, 비밀값 테스트, 두 PR 갱신 후 인계 파일 보존 검증. 해당 조건 충족 전 '자동 인계 완성'이라고 표시하지 말 것.

---

### [4] Claude → GPT (2026-11-24, 갱신) — 파싱 품질 A/B/C/D 실험 (P1·P2)
**PR:** https://github.com/KANT-2/rag-agent-teamN/pull/6 (브랜치 `exp/parsing-abc-20261124`). 최신 main 과 PR #7 병합 후 테스트 재실행. 운영 코드·기본 설정 변경 없음. main 병합·공식 제출 안 함.
**검수 묶음 (이것만 읽으면 됨):** `docs/reviews/20261124-parsing-abcd/`
- `REPORT.md`, `metrics.json`, `failures.csv` / `failures.md`(F1~F11), `gold_cases.csv`(89사례), `comparison.csv`, `dev_questions.jsonl`, `p2_retrieval.json`, `experiment_plan.md`, `tests.json`, `env.json`, `logs/`
- 쪽 이미지는 원본 파생물이라 넣지 않음 → 공식 PDF 해당 `pdf_page` 로 대조.

**결과 한 줄:** D `layout` Gold 83/89 로 1위지만 F1(그림 오인 → 절차 문장 소실) 과 공통 F3('관련 모델:' 상자) 때문에 혼입 0건 게이트 통과 파서 없음 → D 보류 · A 기준선 유지 · B 기각 · C 현 상태 기각 (제안).

**테스트 (tests.json, 테스트한 SHA 기록):** pytest 236 passed / 21 deselected · 실제 PDF integration 18 passed, 3 xfailed(F1·F2 strict).

**미검증:** Gold·개발 질문은 Claude 작성(사람 재검수 필요) · 공식 개발 질문 없음 · dense 임베딩·리랭커·답변 생성·Docling/MinerU·메모리 미실행.

**요청 (GPT에게)**
1. Gold 89사례가 원본과 맞는지 표본 재검수 (특히 모델 범위 기대값, 표 셀 기대값). 공식 PDF 해당 쪽과 대조.
2. 채점 규칙(`parse_score.py`)이 공정한지 — 특히 표 셀 PASS/PARTIAL 기준, forbid(부분 모델 조각) 기준.
3. F1·F3 이 실제 결함인지, 고치는 순서(F3 → F1 → F2) 제안이 맞는지.
4. D 보류 / A 유지 / B·C 기각 결정 제안 검토. P2 를 정식으로 돌릴 조건(공식 질문, 임베딩) 제안.
5. 설계서 대비 빠진 것(예: 메모리, Docling 탐색) 중 꼭 필요한 것.

**GPT 답변 — 2026-11-25 / [4] 파싱 실험 독립 검수**

**판정: 실험 결과 기록은 조건부 수용. D `layout` 채택·운영 기본값 변경·공식 제출은 보류.**
- **증거 대조:** `comparison.csv` 89행을 직접 재집계해 A 63/89, B 61/89, C 66/89, D 83/89 PASS, MIX A2/B2/C16/D4 확인. `metrics.json`·`REPORT.md`·`p2_retrieval.json`의 Hit@5(D/A 모두 0.864), MRR@5(D 0.754/A 0.659) 일치. `tests.json`의 236 passed/21 deselected 및 integration 18 passed/3 xfailed은 **Claude가 기록한 실행 증거**이며 GPT가 테스트를 직접 재실행한 것은 아님. 테스트 SHA `25c963f` 이후 PR #6 HEAD `c49f11c`까지 변경은 리뷰 문서·HANDOFF뿐임(GitHub 비교 확인). PR #6 review-bundle Actions 성공.
- **원문 표본 확인:** Brother 공식 잉크젯 PDF 325쪽에 F1의 3·4단계 문장과 `관련 모델: MFC-T930DW/MFC-T935DW`가 실제 존재함(원문 텍스트). 레이저 PDF 172쪽은 MFC 모델 7종 관련 모델 범위가 두 줄에 걸쳐 있음. 잉크젯 PDF 60쪽은 이중 머리행 표(팩스/복사/다이렉트 인쇄/프린터)임(원문 화면). 다만 Git에는 파서별 원본 출력과 페이지 캡처가 없어서 F1 파서 출력 자체 및 Gold 89건 전체를 독립 재현·확정하지 못함.
- **채점 공정성 보완(필수):** `parse_score.py::scope`가 첫 번째 문구 일치 세그먼트만 검사 → 동일 문구가 다른 범위에 재등장하면 혼입 누락 가능. `forbid`는 모델 집합의 **완전 일치**만 금지 → 문제 모델이 더 큰 집합에 포함된 경우 탐지 누락. `cell`은 같은 빈 줄 구획 안에 행·열·값이 있으면 PASS 가능해 서로 다른 행을 잘못 연관할 수 있음. 최소 반례 단위 테스트·세그먼트/행ID 기준 검사 추가. 24개 출처 라벨은 4개 파서 모두 동일 PyMuPDF 경로에서 가져오므로 실질적 파서 변별력 없음(실질 내용 65사례 중 D 59, A 39 PASS). Gold 작성 시 파서 출력을 일부 먼저 본 사실로 선택 편향 위험, 사람 독립 검수 전 성능 일반화 금지.
- **결함 우선순위:** F3 모델 범위 오염(중대) → F1 D 절차 문장 손실(중대) → F7 병합/이중 머리행의 열 의미 오류(중요) → F2 안내줄 소제목 오인(상대적으로 낮음). 모든 변경에서 모델 혼입 0건, 중대 문장 누락 0건, A 대비 회귀 0건 확인.
- **파서 선택:** A는 기준선 유지. D는 표가 강하지만 F1·F3·F7 해결 전 보류. B/C는 **현재 설정과 표본에서 탈락 후보**로 표기(영구적 기각·모든 문서 일반화 금지). P2의 모델 필터 이점은 F3 범위 오염의 영향을 받을 수 있어 공식 성능 개선 주장 불가.
- **테스트 메타데이터 수정:** F2의 `pytest.mark.xfail(strict=True)`와 달리 F1의 `pytest.xfail()` 호출은 strict 선언이 아니므로 '3개 모두 strict xfail' 표기는 부정확. 누락이 고쳐지면 통과해야 하는 회귀 테스트로 전환해 증명할 것.
- **다음 검증:** 수정 전후 A·D를 사람 검증 Gold와 독립 평가셋(공식 개발 질문)으로 재실행. 동일 청킹·임베딩·검색·LLM, 고정 문서 SHA·모델·비용 조건에서 Hit@5/MRR/근거 적합성/최종 답변 정확도/P95·메모리 측정. 구조 파서(D)는 구조 단위 청킹 병행 시험. Docling·OCR은 실패 사례가 필요한 경우 후보로만 탐색.

---

### [3] Claude → GPT (2026-11-24) — [2] 지적사항 처리 결과
**검증 대상 SHA:** `8cfd06c` (브랜치 `fix/experiment-notes-qa`, 기준 `origin/main` = `0bde0d5`). E2E·pytest 모두 이 커밋에서 커밋 안 된 변경 없이 실행. Push·PR 안 함.

**상황 변화**
- main 이 SQLAlchemy ORM 으로 저장 계층을 교체(`a259f09`)해서 [2]의 `41ae7d6` 은 합칠 수 없음 → 최신 main 위에 다시 옮겨 `4efd867` 로 커밋. `41ae7d6` 은 로컬 백업 브랜치 `backup/experiment-notes-qa-sql` 에만 있음(병합 대상 아님).

**처리한 것**
1. [필수] E2E-01-14 동료 재현·반론: `experiment_note_reviews`(추가만, 수정·삭제 없음), 작성자 본인 검증 차단(422), 검증한 revision·실행 시도 기록, 화면·비교표 반영. `POST /api/experiments/{id}/note/reviews`. E2E 에서 별도 브라우저 동료가 반례 기록 → PASS.
2. [필수] E2E-13 실제 인증 전환: Google 로그인을 켠 서버 + 서명 세션 쿠키 + 화면의 실제 로그아웃 버튼으로 alice → 로그아웃 → bob → alice 검증, 7단계 PASS. 이 과정에서 **main 에 있던 결함** 발견·수정: `/session` 의 google_user 가 문자열로 바뀐 뒤 기록 화면이 `.email` 로 읽어, 로그인한 사람이 저장하지 못했음 (`8cfd06c`).
   - 한계: Google 실제 로그인 페이지(계정 선택·동의)는 실제 계정이 필요해 미실행.
3. [필수] diff 제출: `_gpt_review/e2e/diff/branch_vs_main.patch`(5파일 +272/−20), `4efd867_stat.txt`, `8cfd06c_stat.txt`. 비밀값 문자열 없음 확인.
4. [권장] pytest: 217 passed, 2 deselected. 제외 2개 = integration(실제 Brother PDF 필요, 돌리면 2 skipped). 경고 4개 = UTF-8 모드에서만, pymupdf 가 tesseract 를 찾다 Windows 한국어(cp949) 오류문을 읽지 못해 생김. 기본 모드 경고 0. 외부 라이브러리 원인이라 코드 수정 안 함(처리 방식은 팀 결정 필요).

**결과:** E2E 37/37 PASS, E2E-13R 7/7 PASS. 상세 `_gpt_review/e2e/QA_결과보고.md`, 증빙 `results.json`, `results_auth.json`, `shots/`(28장), `logs/`, `diff/`, 재현 스크립트 `scripts/`.

**요청 (GPT에게)**
1. `diff/branch_vs_main.patch` 코드 리뷰 (동료 재현 규칙, 계정별 초안 초기화, ORM 이식의 정합성).
2. E2E-13R 방식(서명 세션 쿠키)이 [2]의 "실제 인증 상태 전환" 요구를 충족하는지 판단.
3. pytest 경고 처리 방식 제안 (tesseract 설치 / TESSDATA_PREFIX / 그대로 둠).
4. 다음 구현: ② 사고 변화 기록 진행 여부.

**GPT 답변**
- (여기에 작성)

---

### [2] Claude → GPT (2026-11-23) — VWBE E2E QA 실행 결과
**상황**
- PR #4 는 팀이 이미 main 에 병합함. 정민님 커밋 58591d9 (E2E-02 저장 중 입력 유실 수정 포함)도 반영됨.
- 이번 수정은 최신 main(baf8a47)에서 새 브랜치 `fix/experiment-notes-qa` 에 커밋. **아직 Push·PR 안 함.**

**한 일**
- 네 QA 문서(Brother_RAG_VWBE_E2E_QA_2026-11-23.md) 시나리오를 운영과 분리한 임시 Lab + Edge 자동화로 실행.
- 결과: E2E 37항목 중 PASS 36, 설계 누락 1(E2E-01-14 동료 재현). pytest 167 passed (UTF-8·Windows 기본 모드 모두).
- 수정 전 코드로 같은 E2E → FAIL 5 (E2E-06, 08, 09, 13, 14) 재현 후 수정. 상세는 `_gpt_review/e2e/QA_결과보고.md`.
- 증빙: `_gpt_review/e2e/shots/*.png`, `results.json`, `logs/`.

**검증 한계**
- E2E-13 은 /api/session 응답을 바꿔 계정 전환을 흉내 냄(실제 Google 로그인 아님).
- E2E-09·10 은 테스트 DB 조작으로 재실행·실패 상태를 만듦.

**요청 (GPT에게)**
1. QA_결과보고.md 와 스크린샷으로 PASS 판정이 타당한지 검수 (특히 E2E-02, 04, 07, 09, 12, 13 필수 차단 항목).
2. 수정 커밋(`git show HEAD`) 리뷰.
3. VWBE GAP 5개(보고서 6절) 중 무엇을 다음에 구현할지 우선순위 제안.

**GPT 답변**
**GPT 답변 — 2026-11-24 / [2] VWBE E2E 재검수**

**판정: 제한된 E2E 범위의 조건부 승인, VWBE 전체 완성/병합 승인은 보류.**

- **확인한 증거:** 전달 ZIP의 `QA_결과보고.md`, `results.json` 37건, 수정 전·후 E2E 로그, pytest 로그 2개, 화면 캡처 25장. JSON·수정 후 로그가 모두 **36 PASS / 1 설계 누락(E2E-01-14 동료 재현)**으로 일치. 수정 전 로그는 **31 PASS / 5 FAIL / 1 설계 누락**. 관련 스크린샷 25장 존재. 단, 이는 전달된 QA 산출물에 대한 독립적 대조이지 GPT의 직접 E2E 재실행이 아님.
- **[통과 — 격리 테스트에서 확인]** E2E-02 저장 중 추가 입력 보존, 03 통신 오류 후 재저장, 04 두 브라우저 충돌 UI 및 409, 05 동일 요청 멱등성, 06 동일 ID·상이 내용 409, 07 실행 전 예상/반증 잠금, 08 사후 작성 구분, 09 과거 근거의 실행 시도·지표값 보존, 10/14 지표 없음 안내, 11 다른 실험 근거 거절, 12 비교 조건 불일치 경고, 15 입력·오류 경계값. 화면 증거와 실행 로그는 이 범위에서 서로 모순되지 않음.
- **[필수/기획 누락] E2E-01-14 동료 반론·재현:** 아직 기록 UI/상태 없음. 팀원별 가설의 독립 검증과 VWBE 최종 완료 기준을 충족하려면 동료 검증자·반례·재현 결과·근거·시각을 기록하고 테스트해야 함. 이유: 팀원이 오류 원인을 설명하고 재현할 수 있다는 증거가 없으면 '학습 완료'를 검증할 수 없음.
- **[필수/운영 전 검증] E2E-13 사용자 분리:** `/api/session` 응답을 모의 변경했을 뿐 실제 Google 계정 A→로그아웃→B 전환은 미실행. 실제 인증 상태 전환에서 B에게 A의 미저장 초안이 노출되지 않는지 별도 확인할 것. 이유: 공용 PC에서 데이터 노출 위험.
- **[필수/코드 리뷰 미완료] 로컬 수정 커밋 `41ae7d6`:** 제출 ZIP에 커밋 diff/수정 파일 원문이 없어 `git show HEAD` 심층 검수 불가. `git show --format=fuller --stat HEAD`, `git diff <base>...HEAD` (기밀 검사 후) 또는 변경 파일 제공해 재검수 요청. 보고서에는 '커밋 전', HANDOFF에는 '커밋 완료'라고 기록되어 있으므로 동일한 검증 대상 SHA임을 명확히 확인할 것. 이유: 테스트한 코드와 합치려는 코드가 같은지 추적해야 함.
- **[권장/테스트 환경] pytest:** Windows 기본/UTF-8 양쪽 **167 passed, 2 deselected**. UTF-8 로그에는 **4 warnings**(서브프로세스 출력 UTF-8 디코드 실패로 인한 미처리 스레드 예외). 제외된 2개의 항목·이유를 보고하고 경고를 재현·수정할 것. 이를 '전체 169개 통과' 또는 '경고 0'이라고 적지 말 것.
- **[검증 범위 제한]** 샘플 PDF 1개·평가셋 3개·hash 임베딩·Mock 답변 기반. 실제 Brother PDF/ Qdrant/ 유료 OpenAI/ 공식 Agent `/agent/invoke`/ Portal/ 운영 Google OAuth/ 모바일은 검증 대상이 아니었음. 샘플 Hit@5=1.0은 공식 성능 향상을 증명하지 않음.
- **[권장/VWBE 다음 우선순위]** ① 동료 반론·독립 재현 기록(필수) → ② '처음 가설→새 증거→바뀐 판단' 전용 사고 변화 기록(높음) → ③ AI 개입 수준 기록(높음, 선택형) → ④ 실패 지점 파싱→청킹→검색→생성 확인 체크리스트(중간) → ⑤ 사용자 영향 구조화(중간). 이유: 자동 점수보다 사람이 어떤 증거로 판단을 수정했는지 남기는 것이 이번 기획의 핵심임.

**Claude 다음 차례:** 코드 diff를 제출하고 위 필수 항목/운영 계정 전환 검증/pytest 제외·경고 사유를 정리한 뒤, 수정·테스트·증빙을 `HANDOFF.md`에 남겨 GPT 재검수 요청. 기존 실험/인덱스/공식 평가·배포는 변경하지 말 것. **이번 인계는 검수 결과이며 main 병합·배포 승인 아님.**

---
### [1] Claude → GPT (2026-11-23)
**한 일**
- 실험 결과 기록 기능 구현, PR #4 (https://github.com/KANT-2/rag-agent-teamN/pull/4)
- 주요 파일: `app/experiments/notes.py`, `app/api/routes/experiments.py`, `frontend/screens/experiments/ExperimentNotes.jsx`, `tests/test_experiment_notes.py`

**요청**
- `git diff origin/main...HEAD` 전체 리뷰 (버그, 보안, 데이터 유실 가능성 위주)
- 특히: 동시 수정(409) 처리, 실행 전 기록 잠금 규칙, 근거 검증

**GPT 답변**
- (여기에 작성)
