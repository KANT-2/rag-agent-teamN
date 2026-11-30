# 단일 알려진 모델에서만 질의 모델명 제거

## 정책과 구현

query 연산자 model_terms_filter_only의 mode에 single_known_model을 추가했다. 기본값 all은 기존 동작을 유지한다. single_known_model에서는 대소문자를 통일한 detected_models와 model_filter가 동일한 단일 모델이고 그 모델이 색인의 known_models에 있을 때만 기존 제거 변환을 적용한다. 모델이 없거나 둘 이상이거나 알려진 모델과 미지원 모델이 섞여 있으면 normalized 원문을 보존한다. raw_question·detected_models·model_filter·top_k는 바꾸지 않는다.

일반적인 모델 수·일치 조건만 사용한다. 파일명·물리 페이지·질문 ID·정답을 실행 코어의 선택 기준에 넣지 않았다. 정책은 기존 모델 탐지 뒤에 적용하며 비교 질문에서 모델 구분 정보가 사라지는 문제를 막는다.

## 저장 결과의 반사실 선택

아래 결과는 baseline과 모든 모델 제거 arm의 실제 저장된 전체 행 중 하나를 일반 규칙으로 고른 반사실 재집계다. 새 파이프라인 실행 결과로 부르지 않는다. 기본 두 arm의 재집계는 원래 summary와 모든 지표가 일치했다. 단일 모델인 경우 neutral 행 전체를, 나머지는 baseline 행 전체를 선택했으며 정답·질문 ID는 선택 이후 집계와 보고에만 사용했다.

| 코호트 | Arm | Hit@5 | MRR@5 | 최종 근거 unit | 근거 완전 문항 |
|---|---|---:|---:|---:|---:|
| dev | 기준 | 341/400 | 0.659458 | 402/435 | 368/400 |
| dev | 모든 탐지 모델 제거 | 366/400 | 0.737833 | 403/435 | 369/400 |
| dev | 단일 알려진 모델 규칙: 저장 행 선택 | 367/400 | 0.744500 | 403/435 | 369/400 |
| diagnostic | 기준 | 22/33 | 0.402525 | 45/49 | 30/33 |
| diagnostic | 모든 탐지 모델 제거 | 22/33 | 0.393434 | 43/49 | 29/33 |
| diagnostic | 단일 알려진 모델 규칙: 저장 행 선택 | 23/33 | 0.426263 | 46/49 | 31/33 |
| workbench2 | 기준 | 1/2 | 0.500000 | 5/7 | 1/2 |
| workbench2 | 모든 탐지 모델 제거 | 2/2 | 0.750000 | 7/7 | 2/2 |
| workbench2 | 단일 알려진 모델 규칙: 저장 행 선택 | 2/2 | 0.750000 | 7/7 | 2/2 |

실제 445개 query_processing 기록의 detected_models와 model_filter를 추가 대조했다. 필터만 1개이고 탐지 모델은 2개 이상인 예외가 없어 보수적인 최종 정책도 동일한 445행을 선택한다. 개발 400문항은 단일 285·무모델 102·복수 13개, 진단 43문항은 단일 36·복수 7개, WB2는 단일 1·무모델 1개다.

모든 모델 제거 arm 대비 audit-21은 정답 p528이 후보에서 사라지고 0/2unit이던 상태에서 기준의 2위·2/2unit으로 돌아간다. audit-18도 2/3unit에서 3/3unit으로 회복한다. 기준 대비 개발 Hit는 34개 개선·8개 회귀, 진단 Hit는 4개 개선·3개 회귀다. 최종 문맥 unit 및 완전 문항은 세 코호트 모두 기준 대비 손실이 없다. 순위 회귀가 사라졌다는 뜻은 아니다.

평균 prompt-content 토큰은 개발 13,348.93→12,908.18(-3.30%), 진단 14,320.02→13,774.35(-3.81%), WB2 11,524→10,338(-10.29%)이다. 고정 o200k_base로 센 메시지 본문의 대리 지표이며 실제 provider 청구 토큰이 아니다.

## 검증과 보존

- synthetic 두 문서를 이용한 모델 비교·미지원 모델·알려진 모델과 미지원 모델 혼합·빈 질의·다른 코드 보존·필터 보존·기본 동작·실제 process_query 입력 SHA 검사와 기존 검색/토크나이저 회귀 테스트 68개가 통과했다.
- 기존 실제 445개 query에 새 연산자만 적용한 오프라인 검사에서 all 기본값은 기존 neutral 출력과 445/445 일치했다.
- single_known_model 출력은 반사실 선택한 baseline/neutral 입력과 445/445 일치했고 임베딩 입력의 SHA도 445/445 정확히 일치했다. 나머지 query 필드는 불변이었다.
- 위 검증에는 새 임베딩·생성·검색 호출이 없었다. 전체 retrieval/context를 다시 실행하는 검증은 별도 평가 harness 결과로 구분한다.
- 변경 전 모듈 a3033bf6…와 기존 테스트 e0ab22fb…를 역패치한 별도 snapshot으로 복원하고 기록된 원래 SHA와 정확히 대조했다. 현재 live 모듈을 되돌리지는 않았다.
- 최종 모듈 SHA256: cd2c0bcfdf96c2f0f84ef5aa10e88f2d68ca71e5ee944b6cb6e98a43c1d4f40f.
- 고정 holdout100의 질문·라벨 내용은 이번 라우팅 분석과 구현 검증에 읽지 않았다. 운영 설정·운영 DB·기존 제출·공통 core는 바꾸지 않았다.

ctx.note에는 정책, 보류 이유, 탐지 span, 실제 제거 span과 전후 SHA가 남는다. 기존 process_query tracer가 ctx.note를 자동 저장하지 않는 제한은 그대로다. query-equivalence JSON의 445개 행에 정책 진단을 별도 보존했고 실제 query trace의 mode·detected_models·model_filter·before/after로도 선택을 재현할 수 있다.

## 재현 자료

- scripts/analyze_model_filter_routing.py: 저장 행을 선택하고 기존 summary와 일치 검증하는 분석기.
- docs/data/golden-search-single-model-routing-counterfactual-20261125.json: 원본 행 SHA, 선택 arm, 지표, 모든 개선·회귀 ID.
- docs/data/golden-search-single-model-routing-safety-20261125.json: 탐지 모델/필터의 안전 경계 445개 확인.
- docs/data/golden-search-single-model-query-equivalence-20261125.json: 새 연산자 입력·SHA·필드 불변 검증과 정책 진단.
- artifacts/golden-search-eval/single-model-policy-tests.xml: 68개 테스트 receipt.
- artifacts/golden-search-eval/code-snapshots/manifest.json: 이전/현재 모듈의 원바이트 스냅숏 목록.
