# Golden 검색 실험: 토큰 예산과 조건부 점수 시나리오

작성일: 2026-11-25 · 개발 400문항의 실측 프롬프트 평균 사용 · 새 답변 생성 0회

최종 선택본은 single_known_model 질의 정책과 일반 whole-page top20 문맥입니다. 실제 개발 400문항의 평균 P는 10862.9525로 baseline보다 18.62%, 직접 부모 single_model24보다 15.84% 적습니다. 출력256·framing10·60회·M200,000을 가정하면 T=667,737.15, 조정 -26.09점이며 B=81.08을 가정한 조건부 최종값은 54.99입니다. 이 행은 실제 프롬프트를 재현한 결과를 이용했지만 공식 점수·실제 생성 usage를 측정한 행은 아닙니다. [S8] [F4] [F5]

현재 표에 든 whole-page 설정은 개발셋 평균을 그대로 적용한다는 가정 아래 모두 참조 중앙값을 초과합니다. 비교용으로 남긴 가장 작은 프롬프트 평균인 12개 문맥도 출력 128토큰·framing 10토큰·공식 60회로 계산하면 총 404,190토큰입니다. M=200,000에서는 조정이 -15.23점입니다. 기존 점수 81.08을 그대로 가정한 조건부 합계는 65.85점이며, 후보의 실제 공식 점수 예측으로 해석할 수 없습니다. [S4] [F1]

이 문서는 감점 규모를 비교하기 위한 계산표입니다. 개발 프롬프트 평균은 관측값이지만 공식 문제 분포, 출력 길이, 정확한 중앙값과 후보의 답변 점수는 확보되지 않았습니다. 현재 검색 실험은 생성 호출이 없으므로 답변 정확도와 공식 기록 완전성도 측정하지 않았습니다.

## 1. 고정값·관측값·가정

| 항목 | 계산에 사용한 값 | 근거와 지위 |
|---|---:|---|
| 공식 문항·회차 | 30 × 2 = 60 | 사용자가 확인한 횟수. 개발 400문항과 구별 |
| P: 평균 프롬프트 본문 | 아래 8개 실측 평균 | 개발 400문항에서 o200k_base로 센 system+user message content |
| O: 평균 생성 출력 | 128 / 256 / 512 | 가정. 화면 글자 수가 아닌 usage에 집계될 출력 토큰 전체 |
| F: framing 잔차 | 10 | 저장된 gpt-6-luna 요청 65건의 실제 입력 usage−본문 토큰 잔차가 모두 10. 같은 요청 형태·모델·설정이라는 가정으로만 적용 [F2] |
| M: 중앙값 참조 | 100,000 / 150,000 / 200,000 | 정확한 공식 중앙값은 미확인. 비교용 기준 |
| B: 기본 점수 | 81.08 | 사용자 표의 과거 기본 점수. 후보의 실제 기본 점수나 검색 성공률이 아님 |
| complete_records | True | 시나리오 가정. 우리 검색 실험의 생성 0회가 가점 자격을 입증하지는 않음 |

입력 평균에 포함된 것은 프롬프트 본문 토큰입니다. 기존 context_tokens 근사치는 다른 수치이므로 이 점수 계산에 넣지 않았습니다. framing과 출력 토큰을 더한 뒤 60을 곱했습니다. 임베딩 토큰은 현재 Runner의 생성 입력+출력 합계와 별도입니다. [F1] [S1] [S2]

## 2. 산식

~~~text
T = (P + O + F) × 30 × 2

T > M:
  adjustment = -15 × log2(T/M)
T ≤ M, B ≥ 70, complete_records=True:
  adjustment = 5 × (1 - T/M)
그 밖의 경우:
  adjustment = 0

final = min(100, max(0, B + adjustment))
~~~

root 소유 scripts/token_adjustment_scenarios.py를 수정하지 않고 import하여 project()와 score()를 사용했습니다. 중간값·조정·최종값은 반올림하지 않고 계산했고 아래 표시만 소수 둘째 자리로 맞췄습니다. 전체 정밀도 값과 72개 시나리오는 동반 JSON에 있습니다. [F1]

## 3. 실측 평균과 실험 원천

| 실험 원명 | 평균 P | baseline 대비 개발 본문 토큰 감소 | 원천 |
|---|---:|---:|---|
| baseline · 24개 | 13,348.93 | 0.00% | [S1] |
| single_model · 24개 | 12,908.18 | 3.30% | [S2] |
| model_neutral · 24개, replay 부모 | 12,880.97 | 3.51% | [S3] |
| model_neutral · whole-page 12개 | 6,598.50 | 50.57% | [S4] |
| model_neutral · whole-page 16개 | 8,675.94 | 35.01% | [S5] |
| model_neutral · whole-page 20개 | 10,840.47 | 18.79% | [S6] |
| model_neutral · 12개 + 인접 최대 2개 | 7,354.63 | 44.90% | [S7] |
| 최종 selected · single_known_model + whole-page 20개 | 10,862.95 | 18.62% | [S8] |

baseline 원값은 13,348.93이고 single_model 원값은 12,908.1825입니다. whole-page 12/16/20은 model_neutral(원값 12,880.9675)의 저장 post hits를 사용한 context replay입니다. single_model 실제 실행과 동일한 부모라고 합치지 않았습니다. whole-page 원값은 whole-page-frontier.json의 dev token_statistics와 각 dev-summary.json이 일치함을 확인했습니다. 12+인접2는 해당 별도 dev-summary.json에서 읽었습니다. [S1] [S2] [S3] [S7] [F3]

최종 selected는 model_neutral replay와 별개의 실제 파이프라인 실행입니다. 직접 부모 single_model24와 비교한 480문항 전부에서 post hits·질문 입력 SHA·모델 필터가 같고 문맥은 정확히 첫20개였습니다. 신규 literal loss는 진단 두 unit뿐이며, 그룹20과 보안 인쇄4자리의 원본 대체 근거가 실제 selected에 남아 있어 검토된 신규 loss 기준 실제 필수 사실 손실은0입니다. 다중 모델 audit21의 p528도 유지됩니다. 고정 지표를 바꾸지 않았고 전체 답변 정확도100%를 의미하지 않습니다. [R3]

위 감소율은 개발셋의 프롬프트 본문만 비교합니다. 출력·framing까지 같은 비율로 줄어드는 값도, 과거 공식 제출의 총 T가 같은 비율로 줄어든다는 측정값도 아닙니다.

## 4. 중앙값 참조를 넘지 않기 위한 프롬프트 예산

한 질문당 총 예산은 M/60이며, 본문 P의 상한은 M/60 − O − 10입니다.

| M 참조 | 질문당 총 예산 | O=128일 때 P 상한 | O=256일 때 P 상한 | O=512일 때 P 상한 |
|---:|---:|---:|---:|---:|
| 100,000.00 | 1,666.67 | 1,528.67 | 1,400.67 | 1,144.67 |
| 150,000.00 | 2,500.00 | 2,362.00 | 2,234.00 | 1,978.00 |
| 200,000.00 | 3,333.33 | 3,195.33 | 3,067.33 | 2,811.33 |

예를 들어 M=200,000, O=256이면 평균 프롬프트 본문은 3,067.33토큰 이하여야 감점 구간을 벗어납니다. 이는 12개 문맥의 실측 개발 평균 6,598.5보다 작습니다. 평균을 낮추는 후보는 필수 근거 보존과 함께 검토해야 합니다. 12개 문맥으로 줄였을 때 확인한 개발 회귀 6문항 중 실제 필수 사실 부족은 ink216·qsg022의 2문항입니다. 이전 12개 후보의 별도 진단에는 주소록 용량 등 추가 손실도 있었습니다. 최종20개 선택본은 이 후보와 구별하며, 신규 손실 전수를 다시 검토한 결과를 별도 출처에 기록했습니다. [R3] [R1] [R2]

## 5. 조건부 점수표: B=81.08, complete_records=True

각 M 열은 **토큰 조정 / 조건부 최종값**입니다. 모두 동일한 과거 기본 점수 81.08을 가정한 결과이며 후보의 답변 점수 측정값이 아닙니다. 모든 조합에서 T>M이므로 가점은 발생하지 않습니다.

### 평균 출력 128토큰 가정

| 실험 | 시나리오 총 T | M=100,000 조정 / 최종 | M=150,000 조정 / 최종 | M=200,000 조정 / 최종 |
|---|---:|---:|---:|---:|
| baseline · 24개 | 809,215.80 | -45.25 / 35.83 | -36.47 / 44.61 | -30.25 / 50.83 |
| single_model · 24개 | 782,770.95 | -44.53 / 36.55 | -35.75 / 45.33 | -29.53 / 51.55 |
| model_neutral · 24개, replay 부모 | 781,138.05 | -44.48 / 36.60 | -35.71 / 45.37 | -29.48 / 51.60 |
| model_neutral · whole-page 12개 | 404,190.00 | -30.23 / 50.85 | -21.45 / 59.63 | -15.23 / 65.85 |
| model_neutral · whole-page 16개 | 528,836.25 | -36.04 / 45.04 | -27.27 / 53.81 | -21.04 / 60.04 |
| model_neutral · whole-page 20개 | 658,708.05 | -40.79 / 40.29 | -32.02 / 49.06 | -25.79 / 55.29 |
| model_neutral · 12개 + 인접 최대 2개 | 449,557.95 | -32.53 / 48.55 | -23.75 / 57.33 | -17.53 / 63.55 |
| 최종 selected · single_known_model + whole-page 20개 | 660,057.15 | -40.84 / 40.24 | -32.06 / 49.02 | -25.84 / 55.24 |

### 평균 출력 256토큰 가정

| 실험 | 시나리오 총 T | M=100,000 조정 / 최종 | M=150,000 조정 / 최종 | M=200,000 조정 / 최종 |
|---|---:|---:|---:|---:|
| baseline · 24개 | 816,895.80 | -45.45 / 35.63 | -36.68 / 44.40 | -30.45 / 50.63 |
| single_model · 24개 | 790,450.95 | -44.74 / 36.34 | -35.97 / 45.11 | -29.74 / 51.34 |
| model_neutral · 24개, replay 부모 | 788,818.05 | -44.70 / 36.38 | -35.92 / 45.16 | -29.70 / 51.38 |
| model_neutral · whole-page 12개 | 411,870.00 | -30.63 / 50.45 | -21.86 / 59.22 | -15.63 / 65.45 |
| model_neutral · whole-page 16개 | 536,516.25 | -36.35 / 44.73 | -27.58 / 53.50 | -21.35 / 59.73 |
| model_neutral · whole-page 20개 | 666,388.05 | -41.05 / 40.03 | -32.27 / 48.81 | -26.05 / 55.03 |
| model_neutral · 12개 + 인접 최대 2개 | 457,237.95 | -32.89 / 48.19 | -24.12 / 56.96 | -17.89 / 63.19 |
| 최종 selected · single_known_model + whole-page 20개 | 667,737.15 | -41.09 / 39.99 | -32.31 / 48.77 | -26.09 / 54.99 |

### 평균 출력 512토큰 가정

| 실험 | 시나리오 총 T | M=100,000 조정 / 최종 | M=150,000 조정 / 최종 | M=200,000 조정 / 최종 |
|---|---:|---:|---:|---:|
| baseline · 24개 | 832,255.80 | -45.86 / 35.22 | -37.08 / 44.00 | -30.86 / 50.22 |
| single_model · 24개 | 805,810.95 | -45.16 / 35.92 | -36.38 / 44.70 | -30.16 / 50.92 |
| model_neutral · 24개, replay 부모 | 804,178.05 | -45.11 / 35.97 | -36.34 / 44.74 | -30.11 / 50.97 |
| model_neutral · whole-page 12개 | 427,230.00 | -31.43 / 49.65 | -22.65 / 58.43 | -16.43 / 64.65 |
| model_neutral · whole-page 16개 | 551,876.25 | -36.97 / 44.11 | -28.19 / 52.89 | -21.97 / 59.11 |
| model_neutral · whole-page 20개 | 681,748.05 | -41.54 / 39.54 | -32.76 / 48.32 | -26.54 / 54.54 |
| model_neutral · 12개 + 인접 최대 2개 | 472,597.95 | -33.61 / 47.47 | -24.83 / 56.25 | -18.61 / 62.47 |
| 최종 selected · single_known_model + whole-page 20개 | 683,097.15 | -41.58 / 39.50 | -32.81 / 48.27 | -26.58 / 54.50 |

## 6. 과거 표시 감점 -11.49에서 알 수 있는 것

감점을 정확히 -11.49라고 놓으면 T/M = 2^(11.49/15) = 1.700548320128입니다. 중앙값까지 내리려면 기존 T의 1−1/(T/M), 즉 약 41.20%를 줄여야 합니다. 표시값의 반올림을 고려한 비율의 대략 범위는 1.700155455424~1.700941275614입니다.

이 41.2%는 표시된 감점식에서 나온 수학적 관계입니다. 제출 #43의 실제 질문·설정·usage 연결은 미확인입니다. #43은 문항 수가 아닌 제출 번호이며, 이 보고서의 공식 횟수는 30문항×2회=60으로 계산했습니다. 따라서 개발 P 감소율을 미확인 공식 T에 직접 곱해 실제 감점 개선을 확정할 수 없습니다. 정확한 공식 T, 정확한 M, 동일 실행의 B와 기록 완전성을 확보하면 scenario 대신 score()에 관측값을 넣어 계산할 수 있습니다. [F1]

## 7. 답변 목표 및 검증 범위

90~95% 답변 정답 목표는 실제 답변을 채점해야 검증할 수 있습니다. Hit@5는 검색 상위 5개 안의 근거 존재 여부, evidence completeness는 문맥의 지정 근거 충족 여부입니다. 이 비율들을 B에 대입하지 않았습니다. 현재 표에 든 개발 실험의 answer_generation_calls는 모두 0이고 answer_accuracy는 null입니다. [S1]–[S8]

가점에 필요한 B≥70 및 complete_records=True 중 후자는 가정으로만 지정했습니다. 65건의 과거 실제 요청은 framing 추정의 근거이며 이 Round2 후보가 공식 기록을 완전히 남겼다는 증명으로 사용하지 않았습니다. 정확한 공식 중앙값·제출 #43의 실제 질문·설정·usage 연결·새 후보의 실제 기본 점수·출력 usage가 확보되지 않은 한 본문 계산은 모두 조건부입니다.

이 작업은 요약 메타데이터와 기존 보정 요약만 사용했습니다. 고정 평가 100문항의 내용, 운영 DB, 생성 API, 임베딩 API를 조회하거나 호출하지 않았으며 산식 모듈과 앱 코드를 변경하지 않았습니다.

## 8. 재현 자료와 출처

동반 파일: [golden-search-token-scenarios-20261125.json](data/golden-search-token-scenarios-20261125.json). 입력 실측값, 원본 요약 SHA256, framing 요약, 72개 결과의 전체 정밀도, 예산 역산, 모듈 변경 전후 SHA가 들어 있습니다.

아래 링크는 이 보고서가 있는 docs/를 기준으로 한 저장소 경로입니다. 수치는 각 JSON의 요약 필드에서 읽었습니다.

- [S1] [artifacts/golden-search-eval/baseline/dev-summary.json](../artifacts/golden-search-eval/baseline/dev-summary.json) — SHA256 d035cd8a98fd87a7a902e22de5caabaf1b048ad5a0712fbe1dc019f2633fd1fa
- [S2] [artifacts/golden-search-eval/single_model/dev-summary.json](../artifacts/golden-search-eval/single_model/dev-summary.json) — SHA256 1f07dd4ca380723b02a1c889e110d269ddd08266e26b9e4c64816952c9044d58
- [S3] [artifacts/golden-search-eval/model_neutral/dev-summary.json](../artifacts/golden-search-eval/model_neutral/dev-summary.json) — SHA256 f8d8509e836e339ca537343d86f1da46ecb85dc0c6f86f190130bebca505674d
- [S4] [artifacts/golden-search-eval/model_neutral_pages12/dev-summary.json](../artifacts/golden-search-eval/model_neutral_pages12/dev-summary.json) — SHA256 0497a3d1ef0311214ca61d5aefc3183a311e6bac50d77724500d89360ec2d8c4
- [S5] [artifacts/golden-search-eval/model_neutral_pages16/dev-summary.json](../artifacts/golden-search-eval/model_neutral_pages16/dev-summary.json) — SHA256 3869b2c77dd1a2d43ea4c4a7bec6541703856dd7bd6c5db444304ec39a7c0942
- [S6] [artifacts/golden-search-eval/model_neutral_pages20/dev-summary.json](../artifacts/golden-search-eval/model_neutral_pages20/dev-summary.json) — SHA256 7b3b3c7823887e8ee7dc9dc0d75af5e74d34b50d025055f9f247f07019d8042d
- [S7] [artifacts/golden-search-eval/model_neutral_pages12_adjacent2/dev-summary.json](../artifacts/golden-search-eval/model_neutral_pages12_adjacent2/dev-summary.json) — SHA256 758829f9773c19383d81c32179c15f2c8e5f835fb8b62aba14002fa2500bb807
- [F1] [scripts/token_adjustment_scenarios.py](../scripts/token_adjustment_scenarios.py) — SHA256 aabaa5d0b387bb37528bdea7b7677f2f059e96f7b16dd797c66b80a1f97133c8
- [F2] [docs/data/golden-search-token-calibration-20261125.json](../docs/data/golden-search-token-calibration-20261125.json) — SHA256 8058d03dc558ad5c2aee4c182e55f22a845170c530d86366916d51bcc2b87298
- [F3] [artifacts/golden-search-eval/comparisons/whole-page-frontier.json](../artifacts/golden-search-eval/comparisons/whole-page-frontier.json) — SHA256 6bc3ce3fda91418b02555e5c6faa7eeb58d7df95c3be00a5aa08ecad2d8c9603
- [R1] [docs/data/golden-search-whole-page-loss-review-20261125.json](../docs/data/golden-search-whole-page-loss-review-20261125.json) — SHA256 f6aed601d4b3a37410fd84eff8b6bd69ba45fbafcc2213a7da437fd6e00d254c
- [R2] [docs/data/golden-search-context-diagnostic-source-review-20261125.json](../docs/data/golden-search-context-diagnostic-source-review-20261125.json) — SHA256 16f477d66a5bf4e0e9c3f1c9138cb48c24ffe527758e9b784641302b5052557a

- [S8] [artifacts/golden-search-eval/selected/dev-summary.json](../artifacts/golden-search-eval/selected/dev-summary.json) — SHA256 bb74c10b5a846bf4ad11debbd2ca5a80019f3b13e4bc3b6c4536f47f0115c3c9
- [F4] [artifacts/golden-search-eval/selected/config.json](../artifacts/golden-search-eval/selected/config.json) — SHA256 2e928fc8a669e2dcd2500bf151a67300cdc3ac75939ccac14016170fe7d1dd99
- [F5] [artifacts/golden-search-eval/selected/build.json](../artifacts/golden-search-eval/selected/build.json) — SHA256 92f556a9d59bbbe198065be7643a9f9c77caa1b70a6820f649d160a95a691204
- [R3] [docs/data/golden-search-selected-source-review-20261125.json](../docs/data/golden-search-selected-source-review-20261125.json) — SHA256 9096aab36b4c70303e015c5b47091e03685469f335579c814d016dfefb36123d

JSON의 scenario_result_from_unmodified_module.assumptions는 계산기 내부 형식을 유지합니다. bonus_eligible=True는 시나리오 B와 complete_records 가정에서 계산된 값이며, 공식 제출 자격 검증 결과가 아닙니다.
