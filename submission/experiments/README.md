# 실험 진행 방법

우리 팀 방식 (11/20 Slack):

1. 각자 가설을 세운다
2. 근거가 되는 논문을 가져온다
3. 실험해 보고 결과를 공유한다
4. 잘 나온 것은 PPT 에 쓰고, **개인마다 잘 나온 것 1개 + 안 나온 것 1개**를 발표한다

이 폴더는 그 과정을 모두가 **같은 기준**으로 할 수 있게 만든 틀입니다. 역할은 정하지 않고, 누구든 아래 순서대로 하면 됩니다.
모든 명령은 `submission/` 폴더 안에서 실행합니다 (설치는 `submission/README.md`).

## 1. 가설 카드 만들기

- [TEMPLATE.md](TEMPLATE.md) 를 복사해 `experiments/EXP-<번호>-<짧은이름>/card.md` 로 만듭니다.
- 번호가 겹치지 않게 Slack 에 먼저 "EXP-005 제가 씁니다" 라고 남깁니다.
- 가설은 한 문장: **무엇을 바꾸면 → 어떤 지표가 → 왜** 좋아질지.
- 아래 [가설 아이디어](#가설-아이디어-누구-것도-아님-골라-가세요)와 [참고 논문](#참고-논문)에서 골라도 됩니다.

## 2. 기준선과 같은 조건에서 "한 가지만" 바꿔 실행

```powershell
# 기준선 (현재 기본 설정). LLM 답이 실행마다 조금씩 달라서, 비교할 때 기준선도 같이 돌리는 게 좋습니다.
.\.venv\Scripts\python.exe scripts\run_eval.py --name baseline

# 설정만 바꾸는 가설
.\.venv\Scripts\python.exe scripts\run_eval.py --name ctx5 --set CONTEXT_K=5
```

- 코드를 고쳐야 하는 가설은 브랜치 `exp/<이름>` 에서 고친 뒤 같은 명령으로 실행합니다.
- 결과는 `runs/` 에 질문별 원본(답변·근거·검색 후보·재정렬 전후·지연·토큰·채점 이유)으로 남습니다 (Git 제외).
- 38문항 한 번에 약 3~5분, 비용은 문항당 몇 원 수준입니다.

### 바꿀 수 있는 설정 (`rag_agent/config.py` 의 `EXPERIMENT_SETTINGS`)

| 이름 | 기본값 | 뜻 |
| --- | --- | --- |
| `RETRIEVAL_MODE` | hybrid | 검색 구성: vector(A) / hybrid(B) / rerank(C) |
| `SEARCH_K` | 20 | 검색기(Vector·BM25)마다 가져오는 후보 수 |
| `RRF_K` | 60 | RRF 결합 상수 |
| `CONTEXT_K` | 8 | 답변 생성에 넣는 조각 수 |
| `RERANK_CANDIDATES` | 20 | 재정렬할 후보 수 (rerank 일 때) |
| `GEN_REASONING_EFFORT` | low | gpt-6-luna 추론 강도: low / medium / high |

새 설정이 필요하면 `EXPERIMENT_SETTINGS` 에 한 줄 추가하고 코드에서 그 값을 쓰면, `--set` 과 실험 기록에 자동으로 붙습니다.

## 3. 비교 보고서 만들기

```powershell
.\.venv\Scripts\python.exe scripts\compare_runs.py runs\<기준>.summary.json runs\<실험>.summary.json --out experiments\EXP-005-ctx5\report.md
```

지표 비교표(✅ 좋아짐 / ⚠️ 나빠짐), 유형별 정확도, **좋아진 문항·나빠진 문항** 목록이 나옵니다. 발표 사례는 여기서 고릅니다.

## 4. 공유

- Slack 에 카드 경로 + 점수·Answer·Evidence 세 줄 + 좋아진/나빠진 사례 1개씩.
- 카드의 "결론"에 채택 / 기각 / 보류를 적습니다. **안 된 실험도 지우지 않습니다** (발표 재료 + 발제문이 실패 기록을 요구).

## 5. 채택되면 제출 서버에 반영

1. 기본값(또는 코드)을 바꾸는 PR 을 `main` 으로 올립니다.
2. **다른 팀원 1명이 리뷰하고, 같은 명령으로 다시 실행해서 결과를 확인**합니다 (협업·재현성 증빙).
3. 병합 → 다음 공식 제출에 반영 → 공식 점수를 카드에 적습니다.

11/24~29는 하루 2번 중 높은 점수가 반영되므로, 1차는 안정 버전·2차는 채택 후보로 내면 손해가 없습니다.

## 6. 발표 (PPT)

- 개인마다: 잘 된 실험 1개 + 안 된 실험 1개.
- 카드의 "발표용 한 줄" + report 의 비교표 + 대표 사례 1개씩이면 슬라이드 한 장이 됩니다.

## 점수 계산 (연습용 추정)

- 공식 제출 점수 = `100 × (0.7 × Answer Accuracy + 0.3 × Evidence Accuracy)` (지연·토큰은 점수에 안 들어감)
- 우리 추정: Answer 는 근거 없음 문항이면 거부할 때 1, 정답형은 gpt-6-luna 심판이 정답과 비교해 1 / 0.5 / 0 (거부하면 0).
  Evidence 는 거부하지 않은 정답형에서 근거 쪽번호가 정답 쪽과 맞으면 1.
- **38문항 중 1문항 = 약 2.6%**. 실행마다 LLM 답이 조금씩 달라지므로 1~2문항 차이는 "차이 없음"으로 봅니다.

## 연습 질문 세트 (`eval/practice_v1.jsonl`)

- `scripts/make_practice_set.py` 가 설명서 조각에서 자동으로 만든 38문항: 기본·사양, 절차·설정·오류, 유사 제품 기능 구분, 근거 없음.
- **gpt-6-luna 가 만든 문제라 정답이 틀린 것이 섞여 있을 수 있습니다.** 이상한 문항을 발견하면 고쳐서 PR 로 올려 주세요 (`origin` 을 "사람 검토"로).
- 우리 조각에서 뽑아서 실제 평가보다 검색이 쉬울 수 있습니다 → 절대 점수보다 **실험 전후 차이**를 봅니다.
- 공개 DEV 10문항을 받으면 `eval/dev10.jsonl` 로 넣고 `--questions eval/dev10.jsonl` 로 같은 방식으로 돌립니다.

## 가설 아이디어 (누구 것도 아님, 골라 가세요)

| 분야 | 가설 | 바꿀 것 | 참고 논문 |
| --- | --- | --- | --- |
| 검색 | BM25+Vector(RRF)가 Vector 만 쓸 때보다 정확하다 (모델 코드·오류 코드처럼 글자가 딱 맞아야 하는 단어가 많아서) | `RETRIEVAL_MODE=vector` | Cormack 2009, Robertson 2009 |
| 검색 | RRF 상수를 바꾸면 순위가 달라진다 | `RRF_K=10` / `100` | Cormack 2009 |
| 검색 | LLM 재정렬이 정확도를 올린다 | `RETRIEVAL_MODE=rerank` | Sun 2023, Nogueira 2019 |
| 생성 | 근거 조각이 너무 많으면 중간 정보를 놓친다 → 줄이면 좋아진다 | `CONTEXT_K=4` / `12` | Liu 2024 |
| 생성 | 추론을 더 하게 하면 표의 모델 조건을 더 잘 읽는다 | `GEN_REASONING_EFFORT=medium` | Wei 2022 |
| 데이터 | 조각을 더 작게/크게 자르면 검색이 달라진다 | `rag_agent/ingest/chunker.py` 의 `MAX_CHARS` (코드) | Chen 2024 |
| 데이터·검색 | 다른 모델 전용 조각도 낮은 순위로 보여 주면 "유사 제품 기능 구분" 문항이 좋아진다 (지금은 질문 모델 조각만 검색해서 "이 모델은 해당 없음"의 근거를 못 댐) | `rag_agent/retrieval.py` (코드) | 관찰 기반 |
| 질의 | 질문을 가상의 답변 문장으로 바꿔 검색하면 좋아진다 (쿼리 리라이트, 발제문 필수 최적화 후보) | 코드 | Gao 2023, Ma 2023 |
| 최적화 | 캐싱으로 같은 질문의 지연·토큰을 줄인다 (발제문 필수 최적화 후보) | 코드 | — |
| 거부 | 근거가 약할 때만 거부하도록 하면 부당 거부가 준다 | 프롬프트 (코드) | Asai 2024 |
| 평가 | LLM 심판 점수가 사람 채점과 얼마나 맞는지 | 사람이 10문항 채점해 비교 | Zheng 2023, Es 2024 |
| 생성 모델 비교 (필수) | 같은 검색 결과·프롬프트로 생성 모델 2개 비교 | 두 번째 모델 필요 (지급 키는 gpt-6-luna 뿐) | — |

## 참고 논문

> 제목·학회는 각자 원문 링크에서 한 번 더 확인해 주세요.

- Lewis et al., 2020, "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks", NeurIPS — RAG 기본 구조
- Robertson & Zaragoza, 2009, "The Probabilistic Relevance Framework: BM25 and Beyond" — BM25
- Cormack, Clarke & Büttcher, 2009, "Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods", SIGIR — RRF
- Nogueira & Cho, 2019, "Passage Re-ranking with BERT", arXiv — 교차 인코더 재정렬
- Sun et al., 2023, "Is ChatGPT Good at Search? Investigating Large Language Models as Re-Ranking Agents", EMNLP — LLM 재정렬 (https://arxiv.org/abs/2304.09542, 원문 확인함)
- Liu et al., 2024, "Lost in the Middle: How Language Models Use Long Contexts", TACL — 긴 문맥에서 중간 정보 손실
- Shi et al., 2023, "Large Language Models Can Be Easily Distracted by Irrelevant Context", ICML — 관계없는 정보가 섞이면 정확도 하락 (https://arxiv.org/abs/2302.00093, 원문 확인함)
- Cuconasu et al., 2024, "The Power of Noise: Redefining Retrieval for RAG Systems", SIGIR — 관계없어 보이는 문서가 오히려 도움이 될 수 있음 (https://arxiv.org/abs/2401.14887, 원문 확인함)
- Chen et al., 2024, "Benchmarking Large Language Models in Retrieval-Augmented Generation", AAAI — 잡음·거부·정보 통합 능력 평가 (https://arxiv.org/abs/2309.01431, 원문 확인함)
- Wei et al., 2022, "Chain-of-Thought Prompting Elicits Reasoning in Large Language Models", NeurIPS — 단계적 추론
- Chen et al., 2024, "Dense X Retrieval: What Retrieval Granularity Should We Use?", EMNLP — 조각 크기·단위
- Gao et al., 2023, "Precise Zero-Shot Dense Retrieval without Relevance Labels" (HyDE), ACL — 가상 답변으로 검색 (https://arxiv.org/abs/2212.10496, 원문 확인함)
- Bang, 2023, "GPTCache: An Open-Source Semantic Cache for LLM Applications Enabling Faster Answers and Cost Savings", NLP-OSS Workshop — LLM 답변 캐시, 적중 시 2~10배 빠름 보고 (https://aclanthology.org/2023.nlposs-1.24/, 원문 확인함)
- Wang et al., 2024, "Chain-of-Table: Evolving Tables in the Reasoning Chain for Table Understanding", ICLR — 표를 단계적으로 줄여 가며 추론 (https://arxiv.org/abs/2401.04398, 원문 확인함)
- Ma et al., 2023, "Query Rewriting for Retrieval-Augmented Large Language Models", EMNLP — 쿼리 리라이트
- Asai et al., 2024, "Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection", ICLR — 근거 판단·거부
- Zheng et al., 2023, "Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena", NeurIPS — LLM 심판 신뢰도
- Es et al., 2024, "RAGAS: Automated Evaluation of Retrieval Augmented Generation", EACL (Demo) — RAG 자동 평가

## 실험 목록

| 번호 | 제목 | 담당 | 결론 |
| --- | --- | --- | --- |
| [EXP-001](EXP-001-rerank/card.md) | LLM 재정렬(C)이 정확도를 올린다 | 안형준 | 보류: Hit@5 0.64→0.82, Evidence 0.75→0.82, Answer 그대로 |
| [EXP-002](EXP-002-table-row-filter/card.md) | 질문 모델이 아닌 표 행을 빼면 정확도가 오른다 (Shi 2023) | 안형준 | A1 기각 (83.2) · A2 보류 (87.8) — 표 문항이 이미 만점이라 잴 수 없었음 |
| [EXP-003](EXP-003-cross-model-context/card.md) | 다른 모델 조각도 보여 주면 기능 구분이 좋아진다 (Cuconasu 2024, Chen 2024) | 안형준 | **채택 후보: 93.1**, 기능 구분 0.375~0.625 → 0.875 |
| [EXP-004](EXP-004-cache/card.md) | 답변 캐시 (필수 최적화, GPTCache 2023) | 안형준 | 완료: 적중 4ms·토큰 0 / 미적중 2.9초·3,108토큰. 공식 서버는 off |

**기준선 흔들림 (중요)**: 같은 기본 설정(hybrid)을 두 번 돌린 결과 85.13 / 84.10. Answer 0.895 / 0.855, Evidence 0.750 / 0.808,
유사 제품 기능 구분 0.625 / 0.375. → **점수 ±1, 기능 구분 ±0.25(8문항 중 2개)는 실행마다 흔들리는 범위**입니다. 이보다 작은 차이는 "차이 없음"으로 봅니다.
