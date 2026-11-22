# EXP-___ : (짧은 제목)

- 담당:
- 날짜:
- 상태: 진행 중 / 채택 / 기각 / 보류

## 가설 (한 문장)

> 무엇을 바꾸면 → 어떤 지표가 → 왜 좋아질 것이다.

## 근거 논문

- 저자, 연도, "제목", 학회 · 링크:
- 이 논문에서 가져온 생각 한 줄:

## 바꾼 것 (딱 한 가지)

- 예: `RETRIEVAL_MODE` hybrid → rerank

## 고정한 것

- 질문 세트: `eval/practice_v1.jsonl`
- 생성 모델 `gpt-6-luna`, 임베딩 `text-embedding-3-small`
- 나머지 설정: 기준선과 같음 (runs 요약의 settings 참고)

## 실행 명령

```powershell
.\.venv\Scripts\python.exe scripts\run_eval.py --name baseline
.\.venv\Scripts\python.exe scripts\run_eval.py --name (이름) --set (설정)=(값)
.\.venv\Scripts\python.exe scripts\compare_runs.py runs\<기준>.summary.json runs\<실험>.summary.json --out experiments\EXP-___-(이름)\report.md
```

## 결과 ([report.md](report.md))

| 지표 | 기준 | 실험 |
| --- | --- | --- |
| 점수(추정) | | |
| Answer | | |
| Evidence | | |
| Hit@5 (참고) | | |
| 평균 / P95 지연 (참고) | | |

## 대표 사례

- 좋아진 문항:
- 나빠진 문항:

## 결론

- 채택 / 기각 / 보류 — 이유:

## 공식 제출 반영 (선택)

- 날짜 · 제출 회차 · 점수:

## 발표용 한 줄

>
