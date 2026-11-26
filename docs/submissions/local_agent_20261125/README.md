# 11/25 2차 공식 제출용 Team Agent (형준 로컬 실행)

오늘 2차 공식 제출은 랩 서버가 아니라 형준 PC에서 띄운 Agent(`local_agent.py`)로 받습니다.
랩 단계 화면에서는 "모델명 색인(represent models=true)"을 넣을 수 없어서, 같은 랩 코드(`app/`)로 파이프라인만 로컬에서 실행합니다.

## 설정 (`pipeline_config.json`)
- 입력: 4개 설명서 파싱 JSON + 빈 쪽 색인 제외 + 여러 쪽에 걸친 사양 표 12쪽에 앞 쪽 행 머리글 붙임(H5)
  - 파싱 JSON 본문은 저장소에 넣지 않았습니다 (설명서 원문).
- 조각: 900자, 모델명 색인 켬
- 검색: dense 30 + BM25 30 → RRF → 후보 30
- 재정렬: `BAAI/bge-reranker-v2-m3` (post.rerank)
- 문맥: 4개 / 최대 2,800토큰
- 생성: gpt-6-luna, 임베딩: text-embedding-3-small (공식 모델)
- 응답 형식·거절 판단: 랩 `app/submission/runner._response` 그대로

## 규격
- `GET /health`, `POST /agent/invoke {"question": ...}`. 랩 제출 라우트와 같은 v2 계약입니다.
- 실패는 정상 답이나 거절로 숨기지 않고 5xx로 돌려줍니다. 시각·요청 ID·오류 종류는 로컬 로그에 남깁니다.

## 참고
- `local_agent.py`는 형준 PC의 실험 스크립트(gen_mix 등)와 로컬 색인을 불러옵니다. 이 폴더만으로는 실행되지 않습니다.
- 평가 질문, API 키, PDF, 색인은 저장소에 넣지 않았습니다.
