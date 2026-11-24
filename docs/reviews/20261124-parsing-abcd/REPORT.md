# 파싱 품질 A/B/C/D 비교 (P1 원본 대조 · P2 검색) 검수 보고서

> 작성: Claude Code · 날짜: 2026-11-24 · PR: https://github.com/KANT-2/rag-agent-teamN/pull/6
> 파서 표기는 `파싱_품질_실험설계서.md`를 따릅니다: **A `pymupdf`(현재 기본값) · B `pdfplumber` · C `pymupdf4llm` · D `layout`**. 사용자의 첫 지시 표기(A pymupdf / B layout / C pdfplumber)와 다르므로 파서 이름을 항상 함께 씁니다.

## 요약
- **D `layout`이 원본 대조 1위입니다.** 89사례 중 83개 PASS, 모델명 19/19, 표 셀 19/20.
- **결함:** 그림을 표로 오인해 절차 문장을 잃습니다(F1). 그리고 "관련 모델:" 상자를 범위로 쓰지 않는 공통 결함(F3) 때문에 **모델 혼입 0건 게이트를 통과한 파서가 없습니다.**
- **결정 제안:** D 보류 · A 기준선 유지 · B 기각 · C 현 상태 기각.
- **운영 기본값 `pymupdf`는 바꾸지 않았습니다.**

## 무엇을 바꿨나
- **실험에서 바꾼 변수:** 파싱 연산자 하나(A/B/C/D). 각 연산자는 기본 파라미터를 썼습니다.
- **코드 변경:** 운영 코드는 바꾸지 않았습니다. 추가한 파일은 다음과 같습니다.
  - `scripts/experiments/parse_compare.py`: 4개 파서 × 2 PDF 전체 파싱 → 쪽별 본문·모델 범위 JSON
  - `scripts/experiments/parse_score.py`: Gold 사례 단위 채점(모델 범위·표 열 제목-값·절차 순서·각주·인쇄 쪽)
  - `scripts/experiments/parse_coverage.py`: 전체 문서 누락·중복 줄, 쪽당 시간
  - `scripts/experiments/parse_retrieval.py`: 청킹·BM25·모델 필터를 고정하고 Hit@5·MRR@5 측정
  - `tests/integration/test_parsing_regressions.py`: PR #2 두 줄 모델 소제목 회귀 + 알려진 결함 F1·F2 strict xfail
- **PR #6 브랜치에 병합한 것:** 최신 `origin/main`(공유 인덱스, 제출 색인 선택 변경)과 검수 인계 도구 PR #7(`chore/review-handoff`).

## 왜
모델명·표 값·절차·원본 쪽 중 하나라도 파싱에서 틀어지면, 뒤의 청킹·임베딩·검색을 고쳐도 정답 근거를 찾을 수 없습니다. 그래서 파서만 바꿔서 정보 손실과 모델 혼동이 줄어드는지 확인했습니다.

가설 H1~H5는 설계서 2절의 것을 그대로 썼습니다([experiment_plan.md](experiment_plan.md)). 형준님 PR #2의 모델 소제목 누락 사례(잉크젯 405·420, 레이저 142)를 회귀 사례로 넣었습니다.

## 고정 조건
| 항목 | 값 |
|---|---|
| PDF | 잉크젯 `inkjet_dcpt830dw.pdf` 466쪽 SHA256 `8887de50…1287`, 레이저 `laser_dcpl2508dw.pdf` 633쪽 SHA256 `b53fe978…2280`. 공식 지원 사이트(`scripts/download_pdfs.sh`)에서 받았고 Git 제외. 전체 SHA는 `metrics.json` |
| 파서 설정 | 각 연산자 기본 파라미터 |
| 스트림·청킹 | `PipelineConfig()` 기본값(섹션 → 모델 블록 → recursive 600자) |
| 검색(P2) | BM25(kiwi) top5, 질문 대상 모델 필터, 같은 개발 질문 22개 |
| 실행 | 연산자 함수 직접 호출(캐시 미사용), `PYTHONUTF8=1`, 시간은 파서별 **순차 실행** |
| 결정성 | 병렬 실행 결과와 순차 실행 결과로 각각 채점 → comparison 완전 동일 |

## 측정값과 증거
수치는 모두 [metrics.json](metrics.json)과 같습니다. 원본 로그는 `logs/experiment/`에 있습니다.

**P1 원본 대조 Gold (24쪽 · 89사례, [gold_cases.csv](gold_cases.csv) → [comparison.csv](comparison.csv))**

| 유형(사례 수) | A pymupdf | B pdfplumber | C pymupdf4llm | D layout |
|---|---|---|---|---|
| 모델명 (19) | 15 | 15 | 7 (혼입 12) | **19** |
| 조건·'관련 모델' (8) | 4 (혼입 2) | 3 (혼입 2) | 3 (혼입 4) | 4 (혼입 4) |
| 표 셀 연결 (20) | 2 (+부분 1) | 2 (+부분 14) | 14 (+부분 6) | **19** |
| 절차 순서 (8) | 8 | 7 | 8 | 7 |
| 각주·참고 (7) | 7 | 7 | 7 | 7 |
| 그림 쪽 텍스트 (3) | 3 | 3 | 3 | 3 |
| 출처(인쇄·PDF 쪽) (24) | 24 | 24 | 24 | 24 |
| **전체 PASS (89)** | 63 | 61 | 66 | **83** |
| 모델 혼입 합 | 2 | 2 | 16 | 4 |

- 출처가 네 파서 모두 24/24인 이유: 쪽 번호와 목차 경로는 코드상 어느 파서든 PyMuPDF로 읽습니다. 그래서 파서 비교 지표로는 의미가 없습니다.

**전체 문서 (1,099쪽, 자동 지표, `logs/experiment/coverage.log`·`run_sequential_timing.log`)**

| 파서 | 쪽당 ms (잉크젯/레이저) | 실패·빈 쪽 | 누락 줄 상한 (잉크젯/레이저) |
|---|---|---|---|
| A pymupdf | 1.0 / 0.8 | 0 | 기준 |
| B pdfplumber | 46.6 / 33.7 | 0 | 0 / 15 (0.13%) |
| C pymupdf4llm | 341.7 / 349.3 | 0 | 63 (0.79%) / 50 (0.43%) |
| D layout | 71.7 / 100.1 | 0 | 41 (0.51%) / 54 (0.47%) |

- 누락 줄은 상한 추정치입니다. 표를 재배치한 경우도 누락으로 잡힙니다. 쪽을 열어 확인한 실제 손실은 D 잉크젯 325쪽(F1)과 C 잉크젯 157쪽(F10)입니다.

**P2 검색 (P1 상위 D·A, 22문항, [p2_retrieval.json](p2_retrieval.json), [dev_questions.jsonl](dev_questions.jsonl))**

| 파서 | Hit@5 | MRR@5 | 청크 수 | 필터 없을 때 Hit@5 / MRR@5 |
|---|---|---|---|---|
| D layout | 0.864 | 0.754 | 2,188 | 0.818 / 0.617 |
| A pymupdf | 0.864 | 0.659 | 2,012 | 0.773 / 0.580 |

## 반대 결과
- **표 점수 1위 D에 텍스트 손실이 있습니다(F1).** 잉크젯 325쪽 3·4단계 문장이 사라졌습니다. 비슷한 "빈칸 많은 표"가 잉크젯 11개, 레이저 6개 있습니다.
- **C는 표가 개선(14/20)됐지만 모델 혼입이 12건 생겼습니다(F4).** 쪽당 0.35초로 A보다 340배 느립니다. H4 "C가 개선된다"는 반증입니다.
- **P2에서 D가 맞힌 pdev-11(레이저 172쪽)은 F3 혼입 덕분입니다.** 범위가 문서 전체 모델로 넓어서 필터를 통과했습니다. 정답이 아닌 이유로 맞힌 사례입니다.
- **P2 차이는 의미 있다고 말할 수 없습니다.** 문항별로 D 우세 6, A 우세 3, 동률 13입니다. 22문항이고 공식 질문이 아닙니다.
- **H3 "그림 쪽은 이미지 검수가 필요하다"는 이번 표본에서 반증 쪽입니다.** 빈 쪽이 0이고 그림 쪽 텍스트 3/3입니다. 다만 그림이 D의 표 오인(F1)을 일으킵니다.
- **PR #2 원래 증상은 현재 Lab의 A·B·D에서 재발하지 않습니다.** `stream.py::_join_wrapped_model_lines`가 처리합니다. C는 다른 이유(F4)로 실패합니다.

실패 사례 11건은 [failures.csv](failures.csv)에 있고, 상세는 [failures.md](failures.md)에 있습니다.

## 결정
| 파서 | 결정(제안) | 이유 |
|---|---|---|
| D layout | **보류** (유력 후보) | Gold 최고. 하지만 F1 텍스트 손실과 F7 머리행 오류가 있고, 혼입 0건 게이트를 통과하지 못함. F1을 고친 뒤 재검증 |
| A pymupdf | **기준선 유지** | 가장 빠르고 텍스트 손실 없음. 표 열 연결 없음(2/20), F2 조각 |
| B pdfplumber | **기각** | A 대비 개선 없음, 표 열 섞임(F5·F11), 40배 느림 |
| C pymupdf4llm | **기각** (현 상태) | 혼입 12건(F4), 340배 느림 |

어떤 파서도 공식 제출 후보로 채택하지 않습니다. 운영 설정 변경, main 병합, 공식 제출은 하지 않았습니다. 최종 결정은 팀과 GPT 검수 후에 합니다.

## 다음 실험과의 연결
1. **F3를 먼저 고칩니다.** "관련 모델:" 상자를 범위로 쓰게 스트림 규칙을 바꿉니다. 파서와 무관한 가장 큰 혼입 원인입니다. Gold의 조건 사례 8건으로 혼입 0건을 확인합니다.
2. **D의 F1을 고칩니다.** 데이터 행이 없는 표는 본문 줄을 지우지 않게 합니다. 같은 `parse_score.py`로 기준선 A보다 나빠진 사례가 0인지 확인합니다.
3. **F2를 고친 뒤** strict xfail이 PASS로 바뀌는지 확인합니다. 바뀌면 테스트가 알려 줍니다.
4. **그 다음 P2를 정식으로 돌립니다.** 조건은 공식 개발 질문(사람이 확인한 정답 쪽), 고정 임베딩(모델 다운로드 승인 필요), A 대 수정된 D입니다.
5. **청킹 실험과 짝짓습니다.** D는 표 행을 블록으로 내보내므로 "구조 단위 청킹"과 함께 비교합니다. 청크 수 증가(2,012 → 2,188) 자체를 개선으로 보지 않습니다.

## 테스트
[tests.json](tests.json)에 명령, 종료 코드, 요약, 테스트한 SHA가 있고 로그는 `logs/test_*.txt`에 있습니다.

| 명령 | 결과 |
|---|---|
| `python -m pytest -q` | 236 passed, 21 deselected (integration 제외) |
| `python -m pytest -q -rx -m integration tests/integration` | 18 passed, 3 xfailed |
| `python scripts/review/review_bundle.py check --all` | 문제 0건 (커밋 전 마지막 실행) |

- **xfail 3건은 알려진 결함을 의도적으로 기록한 것입니다(strict).**
  - F2: pymupdf에서 `>>` 안내줄 오인 2건
  - F1: layout의 절차 문장 소실 1건
- **deselected 21건은 `integration` 표시 테스트입니다.** 위 두 번째 명령으로 따로 실행했습니다.

## 실행 환경
[env.json](env.json): Windows 11 (10.0.26200), Python 3.13.7, pymupdf 2.1, pdfplumber 0.11.10, pymupdf4llm 2.1, pytest 9.2.0, kiwipiepy 0.24.1.

## 커밋
- **실험(파싱 실행·채점) 시점 코드:** `5397dc6`
- **그 뒤 병합한 커밋:** main과 PR #7
  - main에서 들어온 변경은 `app/core`, `app/operators`, `scripts/experiments`를 바꾸지 않습니다. `git diff --name-only 5397dc6 HEAD -- app/core app/operators scripts/experiments` 결과가 비어 있습니다.
  - 그래서 파싱 결과는 다시 만들지 않았습니다.
- **테스트를 다시 실행한 커밋:** `tests.json`의 `commit`. `check`가 그 이후 `docs/reviews/`·`HANDOFF.md` 밖의 변경이 없음을 검사합니다.
- **브랜치·PR:** `exp/parsing-abc-20261124`, https://github.com/KANT-2/rag-agent-teamN/pull/6. PR #7을 포함하므로 **PR #7을 먼저 병합**해야 합니다.

## 검증되지 않은 항목
- Gold 89사례와 개발 질문 22개는 Claude가 원본 쪽 이미지를 보고 작성했습니다(`review_status` = 사람 재검수 필요).
  - 파서 출력을 본 뒤 작성했으므로 선택 편향이 있을 수 있습니다.
  - 쪽 이미지는 원본 파생물이라 Git에 넣지 않았습니다. 공식 PDF의 `pdf_page`를 열어 대조하세요.
- 24쪽은 위험 쪽 위주로 고른 층화 표본입니다. 전체 문서 비율로 일반화하면 안 됩니다.
- 공식 개발 질문 파일이 없어(템플릿만 있음) P2에 쓰지 못했습니다.
- dense 임베딩, 리랭커, 답변 생성은 실행하지 않았습니다.
- Docling·MinerU·이미지 검색·OCR 탐색은 하지 않았습니다. OCR이 필요한 쪽도 0쪽이었습니다.
- 시간은 이 PC 1회 측정입니다. 메모리는 측정하지 않았습니다.
- 표 셀 판정 규칙은 열 위치 정보가 없는 평문 파서(A·B)에 불리합니다. 의도한 기준입니다.
- PR #6에 연결된 CI는 PR #7의 `review-bundle` 검사뿐입니다.

## GPT 검수 요청
1. Gold 표본 재검수: 모델 범위 기대값과 표 셀 기대값이 원본과 맞는지. 공식 PDF 해당 쪽과 `gold_cases.csv`를 대조해 주세요.
2. 채점 규칙(`scripts/experiments/parse_score.py`)이 공정한지. 특히 표 셀 PASS/PARTIAL 기준과 forbid(부분 모델 조각) 기준.
3. F1·F3가 실제 결함인지, 고치는 순서 F3 → F1 → F2가 맞는지.
4. D 보류 / A 유지 / B·C 기각 제안이 맞는지, 그리고 P2를 정식으로 돌릴 조건.
5. 설계서 대비 빠진 것(메모리, Docling 탐색 등) 중 꼭 필요한 것.
