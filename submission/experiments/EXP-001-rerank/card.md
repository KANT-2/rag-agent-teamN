# EXP-001 : LLM 재정렬(C)이 정확도를 올린다

- 담당: 안형준 (Claude Code 로 실행)
- 날짜: 2026-11-23
- 상태: **보류** — 근거·검색은 좋아졌지만 답변 정확도는 그대로 → 공식 제출로 한 번 더 확인

## 가설 (한 문장)

> Hybrid 검색 후보 20개를 LLM 이 질문과의 관련도로 다시 정렬하면 → 정답 쪽이 위로 올라와서(Hit@5·Evidence) → 답변 정확도도 오를 것이다.

## 근거 논문

- Sun et al., 2023, "Is ChatGPT Good at Search? Investigating Large Language Models as Re-Ranking Agents", EMNLP
- 가져온 생각: LLM 에게 후보 목록 전체를 주고 순위를 매기게 하는 방식(listwise)이 기존 검색 순위보다 정확할 수 있다.
- 비교: Nogueira & Cho, 2019, "Passage Re-ranking with BERT" (교차 인코더 방식, 이번엔 안 씀)

## 바꾼 것 (딱 한 가지)

- `RETRIEVAL_MODE` hybrid → rerank (후보 20개 → LLM 이 상위 8개 선택, 같은 gpt-6-luna)

## 고정한 것

- 질문 세트 `eval/practice_v1.jsonl` 38문항, 생성 모델 gpt-6-luna(추론 low), 임베딩 text-embedding-3-small
- SEARCH_K 20, RRF_K 60, CONTEXT_K 8, 프롬프트 동일

## 실행 명령

```powershell
.\.venv\Scripts\python.exe scripts\run_eval.py --name baseline
.\.venv\Scripts\python.exe scripts\run_eval.py --name rerank --set RETRIEVAL_MODE=rerank
.\.venv\Scripts\python.exe scripts\compare_runs.py runs\20261123-081334_baseline.summary.json runs\20261123-081335_rerank.summary.json --out experiments\EXP-001-rerank\report.md
```

## 결과 ([report.md](report.md))

| 지표 | 기준 (hybrid) | 실험 (rerank) | 차이 |
| --- | --- | --- | --- |
| 점수(추정) | 85.13 | 86.35 | +1.22 |
| Answer | 0.895 | 0.882 | -0.013 (0.5문항) |
| Evidence | 0.750 | 0.821 | **+0.071** |
| Hit@5 (참고) | 0.643 | 0.821 | **+0.179** |
| 근거 없음 거부 / 부당 거부 | 10/10 / 0 | 10/10 / 0 | 같음 |
| 평균 / P95 지연 (참고) | 2.8초 / 4.9초 | 5.8초 / 8.4초 | 약 2배 |
| 문항당 토큰 (참고) | 3,105 | 7,296 | 약 2.3배 |

유형별 Answer: 기본·사양 1.000 → 0.929, 절차·설정·오류 0.923 → 0.923, **유사 제품 기능 구분 0.625 → 0.625 (둘 다 약함)**, 근거 없음 1.000 → 1.000

## 대표 사례

- **좋아진 문항 P017** (기능 구분): "DCP-T730DW 에서 다용도 용지함 … 절차를 쓸 수 있나요?" → 기준은 "네"라고 잘못 답함, 재정렬은 "아니요, 그건 다용도 용지함이 아니라 용지함 절차" 라고 구분.
- **나빠진 문항 P018** (사양): "DCP-L2640DW 의 EAP-TTLS 내부 인증 방법" → 근거 쪽(375쪽)은 같았는데 재정렬 쪽 답에 표에 없는 "GTC" 가 섞임 → 검색이 아니라 **생성 단계 오류**.
- 이전 관찰 (예시 5문항, 11/23 07시): "MFC-L2805DW 피크 소비 전력" 에서 재정렬이 근거를 622쪽 대신 623쪽으로 고름 (답은 맞음).

## 결론

- **검색 품질은 확실히 좋아짐** (Hit@5 +18%p, Evidence +7%p). 공식 점수의 30% 가 Evidence 라서 의미가 있다.
- 답변 정확도는 차이 없음 (1문항 미만, 실행마다 흔들리는 범위). 점수 +1.2 도 같은 이유로 "차이 있음"이라고 단정하기 어렵다.
  (나중에 같은 기준선을 한 번 더 돌려 보니 85.13 → 84.10 으로 ±1점 흔들림 확인. Hit@5 0.643 → 0.821 은 기준선 2회 모두 0.643 이라 확실한 차이.)
- 지연·토큰은 약 2배지만 공식 점수에는 들어가지 않고 60초 안이므로 문제 없음.
- 다음: 11/24 2차 제출에 rerank 로 내서 공식 점수로 확인 (1차는 hybrid 안정 버전).
- 별도 과제: "유사 제품 기능 구분" 은 두 구성 모두 0.625 로 가장 약함 → 검색 범위(다른 모델 조각) 가설로 따로 실험할 만함.

## 공식 제출 반영 (선택)

- (11/24 이후 기록)

## 발표용 한 줄

> "LLM 재정렬은 정답 쪽을 찾는 능력(Hit@5)을 64% → 82% 로 올렸지만, 답의 정확도는 그대로였다 — 검색이 좋아져도 생성 단계에서 표 값을 섞는 실수가 남았다."
