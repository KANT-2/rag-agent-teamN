# 11/27 2차 공식 제출용 Team Agent (형준 로컬 실행)

11/27 2차 공식 제출은 형준 PC에서 띄운 Agent(`code/local_agent.py`, 포트 8001)로 받습니다.
같은 날 1차(#75) 이후 바뀐 서버 코드를 그대로 담은 스냅샷입니다. 실행 파일은 `code/run_agent_v3_keep6_proc_rmin.cmd`입니다.

## 식별값 (서버 코드로 다시 만든 설정이 실행 기록과 일치함을 확인)

| 항목 | 값 |
|---|---|
| 파이프라인 설정 해시 | `a8dd45a3594c` (`pipeline_config.json`) |
| 색인 | `idx_f1fa40df8b`, 조각 1,656개 (빈 쪽 자리표시 118개 포함) |
| 랩 코드(app/) | 커밋 `4cba7d995c1e8d9b59d5d068ba317cff955dfd3b` 을 import (이 커밋의 app/ 와 다름에 주의) |
| 자료 | BROTHER10-PUBLIC-v3 6종 (설명서 2, 빠른 설정 가이드 2, 브로슈어 2) |

## 설정 요약
- 검색: dense 30 + BM25(kiwi) 30 → RRF(k 60) → 후보 30, 모델 필터 켬
- 재정렬: `BAAI/bge-reranker-v2-m3`
- 후처리: rerank → link_expand(N5: 상위 6 + 관련 정보·다음 조각 1) → proc_link(A2: 같은 절차의 질문 모델 분기 조각 최대 4) → spec_footnote(N3) → adf_scope(N3c)
- 문맥: top_k 11, 랩 근사 토큰 예산 7,700
- 생성: gpt-6-luna, 출력 한도 1,600, temperature 보내지 않음(이 모델은 지원 안 함), 빈 답이면 추론 끄고 1회 재시도
- 거절: 랩 `runner._response` 그대로 + '없음'만 쓴 답은 거절 표시. R-min(`AGENT_RMIN=1`): '근거 부족'으로 통째 거절된 응답 중 질문 항목 일부만 '없음'인 답을 살림(추가 LLM 호출은 응답 usage 에 합산)
- 대상 밖 모델만 묻는 질문은 AI 호출 없이 거절(`AGENT_SCOPE_GUARD=1`)
- 공식 문서 목록: 랩 `selection.py` 의 2종을 이 프로세스에서 6종으로 늘림(`local_agent.py` 시작부)

## 규격
- `GET /health`, `POST /agent/invoke {"question": ...}` — 랩 제출 라우트와 같은 v2 계약.
- usage 는 요청 하나에서 부른 모든 생성 API 호출의 공급자 원본 값 합계.
- 실패는 정상 답이나 거절로 숨기지 않고 5xx 로 돌려준다.

## 참고
- 이 폴더만으로는 실행되지 않습니다. 형준 PC의 로컬 색인·파싱 입력(설명서 원문에서 뽑은 본문)이 필요합니다.
- 평가 질문·답, API 키, PDF, PDF에서 뽑은 본문, 색인은 저장소에 넣지 않았습니다(공지 #529·#714).
