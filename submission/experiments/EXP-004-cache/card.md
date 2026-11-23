# EXP-004 : 답변 캐시로 같은 질문의 지연·토큰을 줄인다 (발제문 필수 최적화)

- 담당: 안형준 (구현·실행은 Claude Code, 검토는 형준)
- 날짜: 2026-11-23
- 상태: **구현·측정 완료** — 공식 서버에서 켤지는 운영진 확인 후 결정 (기본값 off)

## 가설 (한 문장)

> 같은 질문·같은 설정·같은 모델·같은 색인이면 저장된 답을 재사용하게 하면 → 적중한 요청의 지연과 토큰·비용이 거의 0 이 된다 → LLM·임베딩 호출을 건너뛰기 때문이다.

## 근거 논문

- Bang, 2023, "GPTCache: An Open-Source Semantic Cache for LLM Applications Enabling Faster Answers and Cost Savings", NLP-OSS Workshop 2023 — https://aclanthology.org/2023.nlposs-1.24/
  - 질문을 먼저 캐시에서 찾고, 없을 때만 LLM 을 부른다. 적중 시 2~10배 빠르다고 보고.
  - 우리와 다른 점: GPTCache 는 의미가 비슷한 질문도 적중시키는 "의미 캐시", 우리는 **글자가 같은 질문만** 적중 (틀린 답을 재사용할 위험을 피하려고).

## 바꾼 것

- `CACHE_MODE` off → on (`rag_agent/cache.py`, `rag_agent/agent.py`)
- 캐시 키 = 질문(공백·대소문자 정리) + 실험 설정 전체 + 생성·임베딩 모델 + 색인 생성 시각 → 설정이나 색인이 바뀌면 자동으로 다른 키
- 저장: `cache/answers.jsonl` (Git 제외). 정상 생성된 답만 저장 (대상 밖 모델·후보 없음은 저장 안 함)

## 실행 명령

```powershell
# 1회차: 모두 미적중(답을 만들어 저장) / 2회차: 모두 적중
.\.venv\Scripts\python.exe scripts\run_eval.py --name cache-miss --set CACHE_MODE=on --no-judge
.\.venv\Scripts\python.exe scripts\run_eval.py --name cache-hit --set CACHE_MODE=on --no-judge
```

## 결과 (38문항, 적중·미적중 분리 — 발제문 STEP 5 요구)

| 구분 | 문항 수 | 평균 지연 | 문항당 토큰 (생성) | 임베딩 호출 |
| --- | --- | --- | --- | --- |
| 미적중 (cache-miss) | 38 | 2,861 ms (P95 6,133 ms) | 3,108 | 있음 |
| **적중 (cache-hit)** | 38 | **4 ms** | **0** | 없음 |

- 적중 답은 저장된 답과 완전히 같음 (answer·evidence·abstained·retrieved_chunk_ids 그대로).
- 비용: 적중 문항은 LLM·임베딩 비용 0. 미적중은 캐시 없이 돌릴 때와 같음.

## 결론과 주의

- 필수 최적화(캐싱)의 구현과 적중·미적중 측정은 완료.
- **공식 평가에는 효과가 거의 없다**: 비공개 문항은 서로 다른 질문이라 적중할 일이 거의 없고, 지연·토큰은 공식 점수에 들어가지 않는다.
- 공지 "질문끼리 정보를 이어 쓰지 마세요(앞 질문 기억 금지)" 와 부딪칠 수 있어, **공식 서버에서는 off 로 둔다**. 켜려면 Portal Q&A 로 먼저 확인.
- 쓸모: 같은 질문으로 반복 시연·개발할 때 비용·시간 절약.

## 발표용 한 줄

> "캐시가 적중하면 2.9초·3,100토큰이 4ms·0토큰이 된다. 하지만 서로 다른 질문만 나오는 공식 평가에서는 적중할 일이 없어서, 점수가 아니라 개발·시연 비용을 줄이는 최적화였다."
