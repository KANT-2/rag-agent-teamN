# 전체 E2E 검사 결과

실행일: 2026-11-24. History API 기반 일반 경로 라우팅으로 전환한 뒤 검사했습니다. 해시 라우팅과 예전 해시 주소를 변환하는 코드는 포함하지 않습니다.

모든 화면의 직접 접속·새로고침, 화면 전환 중 입력 유지, 뒤로·앞으로 가기, 새 탭 열기, 쿼리 값 유지가 통과했습니다. 로그아웃 시 세션을 먼저 비워 보호된 모델 목록 API가 다시 호출되지 않도록 수정했습니다. Python 회귀 검사 204건, 프런트엔드 빌드와 정적 검사도 통과했습니다.

전체 일반 E2E 50개 중 비교 실험 재개 검사에서 B 실행이 끝나기 전에 버튼을 검사하던 대기 조건을 수정했습니다. 양쪽 완료를 기다린 재검사 결과를 반영했으며 이전 실패는 아래 재검사 이력에 남겼습니다. 로그인 E2E 2개와 합쳐 총 52개 시나리오를 검증했습니다.

운영 DB 복제본에서도 보존한 실제 요청 31개를 일반 경로로 모두 열어 답변·Trace 표시를 확인했습니다. 해당 별도 결과는 `.uitest/path-routing-31/migration-browser.json`에 있습니다. 실행 방법은 [E2E 안내](../tests/e2e/README.md)를 참고하세요.

- 시나리오: 52 통과 / 0 실패
- 브라우저 실행 오류: 0건, 예상하지 않은 HTTP 오류: 0건
- 현재 화면의 명시적 버튼 구현 위치: 122/122 클릭 확인
- 공통 래퍼·현재 호출 경로 없는 코드: 3개 별도 분류
- 실제 SQLite·PDF·API·워커 사용. 외부 OpenAI HTTP 응답과 공식 문서 식별 정보는 합성 fixture 사용.
- 실제 Google OAuth 왕복, 외부 MCP 클라이언트, Portal 제출, 운영 Docker/Qdrant 연결은 이 로컬 검사에 포함되지 않음.

## 시나리오

| 결과 | 검사 | 시간 |
|---|---|---|
| 통과 | navigation: all 11 screens, sidebar links and empty states | 0.93초 |
| 통과 | routing: clean URLs, direct loads, reload, history and draft state | 0.96초 |
| 통과 | settings: save, change, clear tab key; model refresh; all themes | 0.36초 |
| 통과 | work: invalid creation, multiple PDFs, queued cancellation | 0.64초 |
| 통과 | work: execute parse | 3.38초 |
| 통과 | work: execute chunking | 2.24초 |
| 통과 | work: execute embed | 2.00초 |
| 통과 | work: execute generation | 4.17초 |
| 통과 | work: preview, save preset and apply query_embedding | 0.58초 |
| 통과 | work: preview, save preset and apply query | 0.59초 |
| 통과 | work: preview, save preset and apply dense | 0.58초 |
| 통과 | work: preview, save preset and apply bm25 | 2.81초 |
| 통과 | work: preview, save preset and apply fusion | 0.55초 |
| 통과 | work: preview, save preset and apply rerank | 0.77초 |
| 통과 | work: preview, save preset and apply context | 0.72초 |
| 통과 | work: preview, save preset and apply prompt | 0.60초 |
| 통과 | work: preview, save preset and apply validation | 0.66초 |
| 통과 | work: compare result, baseline and navigation persistence | 1.91초 |
| 통과 | MCP: pin result, prompt copy, URL/code copy, revoke and close | 1.46초 |
| 통과 | work: rerun confirmation, cancel and PDF figures/internal links | 1.44초 |
| 통과 | PDF: create version, save setting, result pages and existing version | 2.23초 |
| 통과 | chunking: source picker, direct editor actions, save and run | 1.69초 |
| 통과 | embedding: source selection, hash default, full vector show/hide | 2.00초 |
| 통과 | retrieval: chunking search, match and source links | 1.20초 |
| 통과 | retrieval: embedding search, match and source links | 1.15초 |
| 통과 | catalog filters: pdf | 0.85초 |
| 통과 | catalog filters: chunking | 0.82초 |
| 통과 | catalog filters: embedding | 0.88초 |
| 통과 | catalog filters: retrieval | 0.79초 |
| 통과 | experiments: dataset run, quick config, results, judgement and sorting | 4.20초 |
| 통과 | notes: all fields, causes, evidence, save, history and close | 1.06초 |
| 통과 | notes: restored draft discard, both conflict choices and save retry | 1.21초 |
| 통과 | notes: edits during delayed save; draft storage true | 0.42초 |
| 통과 | notes: edits during delayed save; draft storage false | 0.42초 |
| 통과 | experiments: comparison A/B run and answer dialog | 6.60초 |
| 통과 | experiments: resume a comparison interrupted before background execution | 3.69초 |
| 통과 | pagination: 105 real question results, experiments, traces and artifacts | 38.92초 |
| 통과 | index builder: cache controls, index add/remove, presets and queue | 1.91초 |
| 통과 | catalog pagination, source pagination and rerun/existing result actions | 6.30초 |
| 통과 | versions: failed embedding retry and existing version link | 4.09초 |
| 통과 | home: score chart, trace links, cache stage/all clear and toast close | 1.26초 |
| 통과 | traces: filters, graph, waterfall, tabs and run comparison | 7.37초 |
| 통과 | artifacts: all categories, search, row jump and download | 1.51초 |
| 통과 | previews: nested vector/PDF/artifact dialogs, row jump and downloads | 1.55초 |
| 통과 | submission: runner issue, copy, rotate, disable; grading key | 1.30초 |
| 통과 | submission: configure official models, build, confirm/cancel, copy and finish | 3.65초 |
| 통과 | recovery: work result retry and PDF first-page recovery | 0.57초 |
| 통과 | recovery buttons: experiment note and note comparison load retry | 0.67초 |
| 통과 | responsive: mobile navigation, work layout and all screens | 0.73초 |
| 통과 | error states: missing work, missing PDF and retry | 0.31초 |
| 통과 | Google session: encrypted personal key save/change/delete and logout | 1.03초 |
| 통과 | Google session: two-owner work isolation and unauthenticated guard | 0.34초 |

## 재검사 이력

같은 시나리오는 입력한 디렉터리 순서의 마지막 실행 결과로 집계합니다. 이전 실패 기록은 원래 디렉터리에 보존합니다.

- experiments: resume a comparison interrupted before background execution: failed → passed. 이전 기록: /workspace/brother-rag-lab/.uitest/e2e-1795478718145927446, 재검사: /workspace/brother-rag-lab/.uitest/e2e-1795478895234132971

## 버튼별 확인

같은 구현에서 생성되는 반복 행은 구현 위치 하나로 집계합니다. 링크·SVG 버튼·입력·설정 선택은 events.json과 controls.json에 별도로 기록합니다.

| 소스 위치 | 결과 | 실제 클릭한 이름 |
|---|---|---|
| frontend/components/charts.jsx:162 | 클릭 확인 | 나머지 16개 단계 보기 |
| frontend/components/charts.jsx:86 | 클릭 확인 | E2E pagination 1.000 0.905 |
| frontend/components/feedback.jsx:37 | 클릭 확인 | 알림 닫기 |
| frontend/components/feedback.jsx:43 | 클릭 확인 | 취소 |
| frontend/components/feedback.jsx:44 | 클릭 확인 | 연결 해제, 다시 실행, 비우기, 재발급, 인증 해제, 제출 확정, 평가 종료 확인 |
| frontend/components/Modal.jsx:34 | 클릭 확인 | 닫기 |
| frontend/components/pipeline/PipelineEditor.jsx:138 | 클릭 확인 | 계층 빼기 |
| frontend/components/pipeline/PipelineEditor.jsx:152 | 클릭 확인 | ＋ 하위 계층 추가 |
| frontend/components/pipeline/PipelineEditor.jsx:182 | 클릭 확인 | 인덱스 빼기 |
| frontend/components/pipeline/PipelineEditor.jsx:198 | 클릭 확인 | ＋ 인덱스 추가 |
| frontend/components/pipeline/PipelineEditor.jsx:24 | 클릭 확인 | 위로 |
| frontend/components/pipeline/PipelineEditor.jsx:240 | 현재 화면에서 retrieval 편집기를 여는 호출 경로가 없음. |  |
| frontend/components/pipeline/PipelineEditor.jsx:26 | 클릭 확인 | 아래로 |
| frontend/components/pipeline/PipelineEditor.jsx:263 | 현재 화면에서 retrieval 편집기를 여는 호출 경로가 없음. |  |
| frontend/components/pipeline/PipelineEditor.jsx:382 | 클릭 확인 | 파싱 pymupdf, 청킹 1계층, 인덱스 1개 |
| frontend/components/pipeline/PipelineEditor.jsx:80 | 클릭 확인 | 4번째 단계 빼기 |
| frontend/components/previews.jsx:167 | 클릭 확인 | PDF 분석 열기 |
| frontend/components/previews.jsx:278 | 클릭 확인 | 다운로드 |
| frontend/components/previews.jsx:318 | 클릭 확인 | 이동 |
| frontend/components/previews.jsx:82 | 클릭 확인 | 추출된 그림 1 크게 보기 |
| frontend/components/StageSettings.jsx:38 | 클릭 확인 | 저장 |
| frontend/components/ui.jsx:136 | 클릭 확인 | TS-05 오류 해결 11/24 00:07 · 질의 · 실험 · 932ms, runs/run_20261124000717_0738a2fb.json JSON · 22 KB, experiments/exp_20261124000715_7d91a3f4/results.json JSON · 10 KB, traces/tr_20261124000620_474d6d4d/03_dense_retrieval.output.json JSON · 7 KB, indexes/idx_00b712891c/manifest.json JSON · 3 KB, parsed/second_manual__idx_00b712891c.jsonl JSONL · 4 KB |
| frontend/components/ui.jsx:160 | Button 공통 래퍼. 호출 위치의 식별자가 DOM에 전달되므로 각 호출 위치에서 집계. |  |
| frontend/components/ui.jsx:40 | 클릭 확인 | 다시 시도 |
| frontend/screens/Artifacts.jsx:115 | 클릭 확인 | 찾기 |
| frontend/screens/Artifacts.jsx:123 | 클릭 확인 | 이전 |
| frontend/screens/Artifacts.jsx:125 | 클릭 확인 | 다음 |
| frontend/screens/Artifacts.jsx:39 | 클릭 확인 | 다운로드 |
| frontend/screens/BuildIndexDialog.jsx:128 | 클릭 확인 | 취소 |
| frontend/screens/BuildIndexDialog.jsx:129 | 클릭 확인 | 대기열에 추가 |
| frontend/screens/Chunking.jsx:26 | 클릭 확인 | 새 청킹 |
| frontend/screens/Embedding.jsx:31 | 클릭 확인 | 새 임베딩 |
| frontend/screens/embedding/EmbeddingConfigDialog.jsx:114 | 클릭 확인 | sample_manual.pdf, second_manual.pdf · job_20261124000712_0f848142 |
| frontend/screens/embedding/EmbeddingResultDialog.jsx:27 | 클릭 확인 | 전체 벡터 값 보기, 전체 벡터 값 닫기 |
| frontend/screens/embedding/EmbeddingResultDialog.jsx:78 | 클릭 확인 | 청크 2 |
| frontend/screens/embedding/EmbeddingResultDialog.jsx:92 | 클릭 확인 | 이전 |
| frontend/screens/embedding/EmbeddingResultDialog.jsx:94 | 클릭 확인 | 다음 |
| frontend/screens/Experiments.jsx:130 | 클릭 확인 | 새로고침 |
| frontend/screens/Experiments.jsx:131 | 클릭 확인 | 새 데이터셋 실험 |
| frontend/screens/Experiments.jsx:132 | 클릭 확인 | 새 비교 실험 |
| frontend/screens/Experiments.jsx:163 | 클릭 확인 | 더 보기 |
| frontend/screens/Experiments.jsx:171 | 클릭 확인 | 이 설정으로 복제 |
| frontend/screens/experiments/ExperimentDialogs.jsx:35 | 클릭 확인 | 취소 |
| frontend/screens/experiments/ExperimentDialogs.jsx:36 | 클릭 확인 | 비교 실행 |
| frontend/screens/experiments/ExperimentDialogs.jsx:92 | 클릭 확인 | 취소 |
| frontend/screens/experiments/ExperimentDialogs.jsx:93 | 클릭 확인 | 대기열에 추가 |
| frontend/screens/experiments/ExperimentNotes.jsx:121 | 클릭 확인 | 빼기 |
| frontend/screens/experiments/ExperimentNotes.jsx:128 | 클릭 확인 | 실행·Trace 근거 |
| frontend/screens/experiments/ExperimentNotes.jsx:129 | 클릭 확인 | 지표 근거 |
| frontend/screens/experiments/ExperimentNotes.jsx:130 | 클릭 확인 | 검색 결과·기타 |
| frontend/screens/experiments/ExperimentNotes.jsx:328 | 클릭 확인 | 다시 시도 |
| frontend/screens/experiments/ExperimentNotes.jsx:345 | 클릭 확인 | 기록 작성, 기록 수정 |
| frontend/screens/experiments/ExperimentNotes.jsx:353 | 클릭 확인 | 초안 버리기 |
| frontend/screens/experiments/ExperimentNotes.jsx:398 | 클릭 확인 | 내 내용으로 다시 저장 |
| frontend/screens/experiments/ExperimentNotes.jsx:399 | 클릭 확인 | 서버 내용으로 바꾸기 (내 초안 버림) |
| frontend/screens/experiments/ExperimentNotes.jsx:405 | 클릭 확인 | 저장, 다시 저장 |
| frontend/screens/experiments/ExperimentNotes.jsx:407 | 클릭 확인 | 닫기, 변경 취소 |
| frontend/screens/experiments/ExperimentNotes.jsx:471 | 클릭 확인 | 다시 시도 |
| frontend/screens/experiments/ExperimentNotes.jsx:88 | 클릭 확인 | 빼기 |
| frontend/screens/experiments/ExperimentNotes.jsx:95 | 클릭 확인 | 원인 추가 |
| frontend/screens/experiments/ExperimentResults.jsx:116 | 클릭 확인 | 정답, 오답, 미판정 |
| frontend/screens/experiments/ExperimentResults.jsx:141 | 클릭 확인 | #, 정답 순위, 인용, 지연, 판정 |
| frontend/screens/experiments/ExperimentResults.jsx:154 | 클릭 확인 | 더 보기 (5개 남음) |
| frontend/screens/experiments/ExperimentResults.jsx:170 | 클릭 확인 | 이어서 실행 |
| frontend/screens/experiments/ExperimentResults.jsx:176 | 클릭 확인 | 답변 나란히 보기 |
| frontend/screens/Home.jsx:146 | 클릭 확인 | 모두 비우기 |
| frontend/screens/Home.jsx:156 | 클릭 확인 | PDF 파싱 캐시 비우기 |
| frontend/screens/labs/CreateDialog.jsx:28 | 클릭 확인 | 취소 |
| frontend/screens/labs/CreateDialog.jsx:30 | 클릭 확인 | 기존 버전 열기 |
| frontend/screens/labs/CreateDialog.jsx:31 | 클릭 확인 | 파싱 시작, 청킹 시작, 임베딩 시작, 검색 시작 |
| frontend/screens/labs/LabCatalog.jsx:78 | 클릭 확인 | sample_manual.pdf |
| frontend/screens/labs/LabControls.jsx:5 | 클릭 확인 | 파싱 설정 저장, 청킹 설정 저장, 임베딩 설정 저장 |
| frontend/screens/labs/VersionCatalog.jsx:38 | 클릭 확인 | 이전 |
| frontend/screens/labs/VersionCatalog.jsx:40 | 클릭 확인 | 다음 |
| frontend/screens/labs/VersionCatalog.jsx:94 | 클릭 확인 | 다시 임베딩 |
| frontend/screens/Pdf.jsx:35 | 클릭 확인 | 새 파싱 |
| frontend/screens/pdf/PdfParseDialog.jsx:72 | 클릭 확인 | sample_manual.pdf · job_20261124000706_6ea3cd61 |
| frontend/screens/pdf/PdfResultDialogs.jsx:21 | 클릭 확인 | 이전 쪽 |
| frontend/screens/pdf/PdfResultDialogs.jsx:24 | 클릭 확인 | 이동 |
| frontend/screens/pdf/PdfResultDialogs.jsx:25 | 클릭 확인 | 다음 쪽 |
| frontend/screens/pdf/PdfResultDialogs.jsx:80 | 클릭 확인 | 첫 쪽 보기 |
| frontend/screens/Retrieval.jsx:44 | 클릭 확인 | 인덱스 빌드… |
| frontend/screens/Retrieval.jsx:45 | 클릭 확인 | 새 검색 |
| frontend/screens/Settings.jsx:58 | 클릭 확인 | 로그아웃 |
| frontend/screens/Settings.jsx:81 | 클릭 확인 | 저장, 키 변경 |
| frontend/screens/Settings.jsx:84 | 클릭 확인 | 지우기 |
| frontend/screens/Settings.jsx:85 | 클릭 확인 | 이 탭의 키 저장 |
| frontend/screens/Settings.jsx:94 | 클릭 확인 | 모델 목록 갱신 |
| frontend/screens/Submission.jsx:176 | 클릭 확인 | 후보 인덱스 빌드 |
| frontend/screens/Submission.jsx:177 | 클릭 확인 | 제출 |
| frontend/screens/Submission.jsx:192 | 클릭 확인 | Runner Bearer 토큰 복사, Base URL 복사, 커밋 SHA 복사, 메모 복사 |
| frontend/screens/Submission.jsx:238 | 클릭 확인 | 토큰 발급, 토큰 재발급 |
| frontend/screens/Submission.jsx:241 | 클릭 확인 | 인증 해제 |
| frontend/screens/Submission.jsx:273 | 클릭 확인 | 평가 종료 |
| frontend/screens/Submission.jsx:300 | 클릭 확인 | 상태 새로고침 |
| frontend/screens/Submission.jsx:59 | 클릭 확인 | 키 저장 |
| frontend/screens/Traces.jsx:132 | 클릭 확인 | 찾기 |
| frontend/screens/Traces.jsx:151 | 클릭 확인 | 더 보기 |
| frontend/screens/Traces.jsx:167 | 클릭 확인 | 새로고침 |
| frontend/screens/Traces.jsx:177 | 클릭 확인 | 실행 비교, 단계 |
| frontend/screens/traces/RunComparison.jsx:190 | 클릭 확인 | A와 B 바꾸기 |
| frontend/screens/traces/RunComparison.jsx:192 | 클릭 확인 | 비교 |
| frontend/screens/workbench/McpConnections.jsx:100 | 클릭 확인 | MCP 연결 |
| frontend/screens/workbench/McpConnections.jsx:108 | 클릭 확인 | 닫기 |
| frontend/screens/workbench/McpConnections.jsx:120 | 클릭 확인 | 결과 고정 |
| frontend/screens/workbench/McpConnections.jsx:139 | 클릭 확인 | 프롬프트 복사 |
| frontend/screens/workbench/McpConnections.jsx:151 | 클릭 확인 | 승인 코드 발급 |
| frontend/screens/workbench/McpConnections.jsx:152 | 클릭 확인 | 연결 해제 |
| frontend/screens/workbench/McpConnections.jsx:16 | 클릭 확인 | MCP 주소 복사, 일회용 승인 코드 복사 |
| frontend/screens/workbench/StageForm.jsx:102 | 클릭 확인 | 테스트 실행 |
| frontend/screens/workbench/StageForm.jsx:103 | 클릭 확인 | 인용 검증 실행 |
| frontend/screens/workbench/StageForm.jsx:107 | 클릭 확인 | 다음 |
| frontend/screens/workbench/StageForm.jsx:112 | 클릭 확인 | 프리셋으로 저장 |
| frontend/screens/workbench/StageForm.jsx:98 | 클릭 확인 | 이 단계 실행, 답변 생성 |
| frontend/screens/workbench/WorkDetail.jsx:101 | 클릭 확인 | 다시 불러오기 |
| frontend/screens/workbench/WorkDetail.jsx:109 | 클릭 확인 | 이전 |
| frontend/screens/workbench/WorkDetail.jsx:112 | 클릭 확인 | 다음 |
| frontend/screens/workbench/WorkDetail.jsx:32 | 클릭 확인 | 실행 취소 |
| frontend/screens/workbench/WorkDetail.jsx:52 | 클릭 확인 | 이전 쪽 |
| frontend/screens/workbench/WorkDetail.jsx:57 | 클릭 확인 | 이동 |
| frontend/screens/workbench/WorkDetail.jsx:58 | 클릭 확인 | 다음 쪽 |
| frontend/screens/workbench/WorkDetail.jsx:91 | 클릭 확인 | 이 결과로 비교 작업 만들기 |
| frontend/screens/workbench/WorkList.jsx:42 | 클릭 확인 | 작업 시작 |
| frontend/screens/workbench/WorkResults.jsx:123 | 클릭 확인 | chunk 청크 1로 이동 |
| frontend/screens/workbench/WorkResults.jsx:89 | 클릭 확인 | 1. 스캐너 커버를 들어 올 · PDF 3쪽 |
