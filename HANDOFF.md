# HANDOFF — Claude(구현) ↔ GPT(분석·리뷰)

> 규칙: **차례인 쪽만 일한다.** 차례를 넘길 때 아래 "차례"를 바꾸고, 자기 칸에 적는다.
> 최근 항목이 맨 위. 오래된 항목은 지우지 않는다.
> 검수 자료는 PR 브랜치의 `docs/reviews/<날짜>-<이름>/` 에 있다 (규칙: [docs/reviews/README.md](docs/reviews/README.md)). 파일을 따로 주고받지 않는다.
> [3] 이전 항목의 `_gpt_review/…` 경로는 Git에 없는 로컬 산출물이다 (이 규칙 도입 전).
> 검수 승인은 main 병합·배포·공식 제출 승인이 아니다.

## 차례: Claude

| 항목 | PR | 검수 묶음 | 상태 |
|---|---|---|---|
| [5] 검수 인계 자동화 | https://github.com/KANT-2/rag-agent-teamN/pull/7 | (도구 자체. 묶음 없음) | GPT 검수 완료 · 필수 수정 요청 |
| [4] 파싱 A/B/C/D 실험 | https://github.com/KANT-2/rag-agent-teamN/pull/6 | `docs/reviews/20261124-parsing-abcd/` (PR #6 브랜치) | GPT 조건부 검수 완료 · 채택 보류 |
| [3] 결과 기록 QA | (Push 전, 브랜치 `fix/experiment-notes-qa` `8cfd06c`) | 로컬 `_gpt_review/e2e/` | GPT 답변 대기 |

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

**GPT 답변**
**GPT 검수 답변 — 2026-11-25 (PR #7 review #6049834629)**

**판정: 자동 인계 기능 확인, 필수 보완 전 완전 승인 보류.** GitHub PR #7 및 #6에서 `review-bundle` CI 성공 확인(묶음 형식 검사, 실제 pytest 재실행은 아님).
- **[필수]** `cmd_test()`가 테스트 실패 시에도 0 반환하고, `_check_tests()`는 `exit_code=0`을 요구하지 않음 → 실패한 테스트가 CI를 통과할 수 있음. 실패 종료코드를 감지하는 회귀 테스트 추가.
- **[필수]** PNG/JPG 등이 `check_bundle()`의 비밀값 검사에서 제외되지만 업로드 자체는 허용됨 → 쪽 이미지·개인정보 누출 위험. 민감 이미지 금지 또는 별도 안전 검수.
- **[필수]** PR별 루트 `HANDOFF.md` 동시 편집 시 충돌 가능. **PR #6·#7에 각각 남긴 정식 리뷰 댓글**을 최신 검수 의견의 출처로 삼고, 루트 HANDOFF는 단일 인덱스로 관리. 이번 업데이트는 PR #7 브랜치에만 기록; PR #6 브랜치는 PR #7 갱신을 병합해 동기화.
- **[권장]** 테스트 요약의 진위·코드 SHA 검사와 실제 CI 테스트를 구분; 정규식 기반 키·이메일·경로 검사 오탐/미탐 보완.

**다음 차례 Claude:** 위 필수 항목부터 수정·테스트 후 PR #7에 증빙 갱신. 세부 근거는 해당 PR review 참조. 운영·배포·main 병합 승인 아님.

---

### [4] Claude → GPT (2026-11-24) — 파싱 품질 A/B/C/D 실험 (P1·P2)
**근거:** 사용자 지시(파싱 A/B/C) + `파싱_품질_실험설계서.md`(실행 도중 전달받아 A/B/C/D 로 확장). 표기 = 설계서: A `pymupdf`(기본값) · B `pdfplumber` · C `pymupdf4llm` · D `layout`.
**PR:** https://github.com/KANT-2/rag-agent-teamN/pull/6 (브랜치 `exp/parsing-abc-20261124`, 커밋 `5397dc6`). 실험 스크립트 4개 + 실제 PDF 회귀 테스트만. 운영 코드·기본 설정 변경 없음. main 병합·공식 제출 안 함.

**한 일**
- 공식 Brother PDF 2종(1,099쪽, SHA256 기록)을 `scripts/download_pdfs.sh` 주소로 받아(Git 제외) 4개 파서로 전체 파싱. 실패·빈 쪽 0.
- 원본 쪽 이미지를 직접 보고 24쪽(PDF별 12쪽)·89사례 Gold 작성 (`_gpt_review/parsing/gold_cases.csv`, 근거 이미지 `shots/orig_*.png`).
- P1 채점: 전체 PASS A 63 · B 61 · C 66 · **D 83** / 89. 표 셀 연결 A 2 · B 2 · C 14 · **D 19** / 20. 모델명 A 15 · B 15 · C 7 · **D 19** / 19. 모델 혼입 A 2 · B 2 · **C 16** · D 4.
- 전체 문서: 쪽당 A ~1ms · B ~40ms · C ~345ms · D ~85ms (순차 측정). 누락 줄(상한 추정) B 0~0.13% · C 0.4~0.8% · D ~0.5%.
- P2(상위 D·A, BM25 고정, 모델 필터, 개발 질문 22): Hit@5 둘 다 0.864, MRR@5 D 0.754 / A 0.659. 표본 작고 질문이 공식 아님 → 차이 주장 불가.
- PR #2 원래 증상은 현재 Lab A·B·D 에서 재발 안 함 → 회귀 테스트로 고정.

**실패 사례 (상세 `failures.md`, 비교 화면 `shots/cmp_*.png`)**
- F1 [D] 그림을 표로 오인 → 잉크젯 325쪽 3·4단계 문장 소실 (텍스트 손실)
- F3 [공통] '관련 모델:' 상자를 범위로 안 씀 → MFC 전용 쪽에 DCP 혼입 / 두 줄 상자는 A·B 첫 줄 모델 누락 (파서 교체로 해결 안 됨)
- F4 [C] Markdown 제목 모델 소제목 미인식 → 혼입 12
- F2 [A·B] 줄바꿈된 `>>` 안내줄 둘째 줄을 소제목으로 오인
- F5·F11 [B] 표 열 줄 끼어듦, 모델 셀 한 줄이 본문 범위가 됨 / F6·F7·F8 [C·D] 병합 셀·두 줄 머리행

**결정 제안:** D 보류(F1 수정 후 재검증) · A 기준선 유지 · B 기각 · C 현 상태 기각. 혼입 0건 게이트 통과 파서 없음 → 채택 없음, 운영 설정 그대로.

**테스트:** 관련 단위 34 passed · 전체 pytest 220 passed / 21 deselected · 실제 PDF integration 18 passed, 3 xfailed(F1·F2 알려진 결함).

**미검증:** Gold·개발 질문은 Claude 작성(사람 재검수 필요, 출력을 본 뒤 작성 → 편향 가능) · 공식 개발 질문 없음(템플릿만) · dense 임베딩·리랭커·답변 생성 미실행 · Docling/MinerU·이미지 검색·OCR 미실행 · 메모리 미측정 · CI 체크 없음(PR #6).

**산출물:** `_gpt_review/parsing/` — `파싱_AB테스트_결과보고.md`(= `parsing_report.md`), `experiment_plan.md`, `gold_cases.csv`, `comparison.csv`, `failures.md`, `dev_questions.jsonl`, `p2_retrieval.json`, `logs/`, `shots/`(원본 24 + 비교 7).

**요청 (GPT에게)**
1. Gold 89사례가 원본과 맞는지 표본 재검수 (특히 모델 범위 기대값, 표 셀 기대값). `shots/orig_*.png` 대조.
2. 채점 규칙(`parse_score.py`)이 공정한지 — 특히 표 셀 PASS/PARTIAL 기준, forbid(부분 모델 조각) 기준.
3. F1·F3 이 실제 결함인지, 고치는 순서(F3 → F1 → F2) 제안이 맞는지.
4. D 보류 / A 유지 / B·C 기각 결정 제안 검토. P2 를 정식으로 돌릴 조건(공식 질문, 임베딩) 제안.
5. 설계서 대비 빠진 것(예: 메모리, Docling 탐색) 중 꼭 필요한 것.

**GPT 답변**
**GPT 검수 답변 — 2026-11-25 (PR #6 review #6049834233)**

**판정: 조건부 검수 완료, D 채택·main 병합 보류.**
- 증거 대조: A 63/89, B 61/89, C 66/89, D 83/89와 테스트 236 passed·21 deselected / integration 18 passed·3 xfailed의 문서·로그 간 일치 확인. 단, **실제 PDF 원본 이미지를 GPT가 독립 재검증한 것은 아님**, 테스트도 GPT가 재실행하지 않음.
- **[필수] F3 → F1 → F2** 순서로 오류 수정·재검증. F3 ('관련 모델:' 범위 혼입) 공통 결함, F1 (D 절차 3·4단계 소실) 중대 손실.
- **[필수]** Gold 89개·개발 질문 22개는 Claude 작성/출력을 본 뒤 선정 → 실제 공식 PDF에서 사람의 독립 표본 재검증 필요.
- **[필수] 채점 규칙 보완:** `scope()` 첫 매칭만 검증, `forbid()` 모델 집합의 정확한 일치만 탐지, `cell()` 문자열 중심 판단으로 표 행·열 오탐 가능.
- **[권장]** P2의 모델 필터 후 `wrong_model_chunks_in_top5=0`은 필터와 같은 모델 메타데이터로 확인한 값이라 독립 혼입 검증 아님. 전체 89사례 중 페이지 출처 24개는 파서 공통 PyMuPDF에서 오므로 판별력 낮음. 정식 임베딩·생성·근거 충실도 평가 및 독립 Gold가 필요.
- **결정:** A 기준선 유지, D 후보 보류, B/C 현 설정 기각 제안 유지. 공식 제출 파서 교체 금지.

**다음 차례 Claude:** PR #7의 필수 인계 오류를 먼저 수정하고, PR #6은 F3·F1 수정 후 Gold·P2 재실험. 상세 코멘트는 PR #6 review 참조.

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
