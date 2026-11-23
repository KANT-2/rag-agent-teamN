# 전체 E2E 검사 결과

실행일: 2026-11-23. Playwright 1.64.1과 Chromium, 1440×1000 및 390×844 화면, 격리된 합성 PDF·SQLite·실제 API·워커를 사용했습니다.

제출 화면에서 작업 설정이 다른 탭에서 변경된 뒤 상태 새로고침 시 이전 제출 준비 상태가 남는 문제를 수정했습니다. 작업 revision을 조회 의존성에 포함하고 해당 동작을 E2E에 추가했습니다.

추가 검증: pytest 178건 통과, 실제 PDF 통합 2건 통과, 프런트엔드 빌드·Python/JavaScript 정적 검사·git diff --check 통과.

배포 직전 GitHub에서 확인한 MCP SDK 보안 경고 5건에 대응해 `mcp==1.30.0`으로 업데이트했습니다. 업데이트 후 실제 PDF 통합을 포함한 전체 180개 테스트, MCP 고정·복사·승인 코드·연결 해제 브라우저 재검사, Python 의존성 일관성 검사가 통과했습니다.

재실행 방법은 [E2E 실행 안내](../tests/e2e/README.md)를 참고하세요. 원시 실행 기록은 `.uitest/e2e-1795446579096192929`와 `.uitest/e2e-1795445732123326980`에 있습니다.

- 시나리오: 51 통과 / 0 실패
- 브라우저 실행 오류: 0건, 예상하지 않은 HTTP 오류: 0건
- 현재 화면의 명시적 버튼 구현 위치: 122/122 클릭 확인
- 공통 래퍼·현재 호출 경로 없는 코드: 3개 별도 분류
- 실제 SQLite·PDF·API·워커 사용. 외부 OpenAI HTTP 응답과 공식 문서 식별 정보는 합성 fixture 사용.
- 실제 Google OAuth 왕복, 외부 MCP 클라이언트, Portal 제출, 운영 Docker/Qdrant 연결은 이 로컬 검사에 포함되지 않음.

## 시나리오

| 결과 | 검사 | 시간 |
|---|---|---|
| 통과 | navigation: all 11 screens, sidebar links and empty states | 0.92초 |
| 통과 | settings: save, change, clear tab key; model refresh; all themes | 0.35초 |
| 통과 | work: invalid creation, multiple PDFs, queued cancellation | 0.73초 |
| 통과 | work: execute parse | 3.44초 |
| 통과 | work: execute chunking | 2.25초 |
| 통과 | work: execute embed | 2.03초 |
| 통과 | work: execute generation | 4.20초 |
| 통과 | work: preview, save preset and apply query_embedding | 0.56초 |
| 통과 | work: preview, save preset and apply query | 0.53초 |
| 통과 | work: preview, save preset and apply dense | 0.62초 |
| 통과 | work: preview, save preset and apply bm25 | 2.82초 |
| 통과 | work: preview, save preset and apply fusion | 0.57초 |
| 통과 | work: preview, save preset and apply rerank | 0.54초 |
| 통과 | work: preview, save preset and apply context | 0.56초 |
| 통과 | work: preview, save preset and apply prompt | 0.55초 |
| 통과 | work: preview, save preset and apply validation | 0.60초 |
| 통과 | work: compare result, baseline and navigation persistence | 1.99초 |
| 통과 | MCP: pin result, prompt copy, URL/code copy, revoke and close | 1.43초 |
| 통과 | work: rerun confirmation, cancel and PDF figures/internal links | 1.54초 |
| 통과 | PDF: create version, save setting, result pages and existing version | 2.10초 |
| 통과 | chunking: source picker, direct editor actions, save and run | 1.66초 |
| 통과 | embedding: source selection, hash default, full vector show/hide | 1.33초 |
| 통과 | retrieval: chunking search, match and source links | 1.24초 |
| 통과 | retrieval: embedding search, match and source links | 1.19초 |
| 통과 | catalog filters: pdf | 0.81초 |
| 통과 | catalog filters: chunking | 0.78초 |
| 통과 | catalog filters: embedding | 0.77초 |
| 통과 | catalog filters: retrieval | 0.76초 |
| 통과 | experiments: dataset run, quick config, results, judgement and sorting | 2.48초 |
| 통과 | notes: all fields, causes, evidence, save, history and close | 0.83초 |
| 통과 | notes: restored draft discard, both conflict choices and save retry | 1.15초 |
| 통과 | notes: edits during delayed save; draft storage true | 0.45초 |
| 통과 | notes: edits during delayed save; draft storage false | 0.42초 |
| 통과 | experiments: comparison A/B run and answer dialog | 7.19초 |
| 통과 | experiments: resume a comparison interrupted before background execution | 4.11초 |
| 통과 | pagination: 105 real question results, experiments, traces and artifacts | 23.07초 |
| 통과 | index builder: cache controls, index add/remove, presets and queue | 1.76초 |
| 통과 | catalog pagination, source pagination and rerun/existing result actions | 6.15초 |
| 통과 | versions: failed embedding retry and existing version link | 1.91초 |
| 통과 | home: score chart, trace links, cache stage/all clear and toast close | 1.27초 |
| 통과 | traces: filters, graph, waterfall, tabs and run comparison | 5.21초 |
| 통과 | artifacts: all categories, search, row jump and download | 1.17초 |
| 통과 | previews: nested vector/PDF/artifact dialogs, row jump and downloads | 1.77초 |
| 통과 | submission: runner issue, copy, rotate, disable; grading key | 1.30초 |
| 통과 | submission: configure official models, build, confirm/cancel, copy and finish | 2.50초 |
| 통과 | recovery: work result retry and PDF first-page recovery | 0.47초 |
| 통과 | recovery buttons: experiment note and note comparison load retry | 0.58초 |
| 통과 | responsive: mobile navigation, work layout and all screens | 0.48초 |
| 통과 | error states: missing work, missing PDF and retry | 0.27초 |
| 통과 | Google session: encrypted personal key save/change/delete and logout | 2.09초 |
| 통과 | Google session: two-owner work isolation and unauthenticated guard | 0.30초 |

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
| frontend/components/ui.jsx:136 | 클릭 확인 | TS-05 오류 해결 11/23 15:11 · 질의 · 실험 · 420ms, runs/run_20261123151109_e73be7e5.json JSON · 22 KB, experiments/exp_20261123151109_6d5b8de6/results.json JSON · 10 KB, traces/tr_20261123151032_703a6032/03_dense_retrieval.output.json JSON · 7 KB, indexes/idx_fb86b6ff70/manifest.json JSON · 3 KB, parsed/second_manual__idx_fb86b6ff70.jsonl JSONL · 4 KB |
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
| frontend/screens/embedding/EmbeddingConfigDialog.jsx:114 | 클릭 확인 | sample_manual.pdf, second_manual.pdf · job_20261123151106_d0b5e28d |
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
| frontend/screens/pdf/PdfParseDialog.jsx:72 | 클릭 확인 | sample_manual.pdf · job_20261123151103_e979ca5d |
| frontend/screens/pdf/PdfResultDialogs.jsx:21 | 클릭 확인 | 이전 쪽 |
| frontend/screens/pdf/PdfResultDialogs.jsx:24 | 클릭 확인 | 이동 |
| frontend/screens/pdf/PdfResultDialogs.jsx:25 | 클릭 확인 | 다음 쪽 |
| frontend/screens/pdf/PdfResultDialogs.jsx:80 | 클릭 확인 | 첫 쪽 보기 |
| frontend/screens/Retrieval.jsx:44 | 클릭 확인 | 인덱스 빌드… |
| frontend/screens/Retrieval.jsx:45 | 클릭 확인 | 새 검색 |
| frontend/screens/Settings.jsx:57 | 클릭 확인 | 로그아웃 |
| frontend/screens/Settings.jsx:80 | 클릭 확인 | 저장, 키 변경 |
| frontend/screens/Settings.jsx:83 | 클릭 확인 | 지우기 |
| frontend/screens/Settings.jsx:84 | 클릭 확인 | 이 탭의 키 저장 |
| frontend/screens/Settings.jsx:93 | 클릭 확인 | 모델 목록 갱신 |
| frontend/screens/Submission.jsx:177 | 클릭 확인 | 후보 인덱스 빌드 |
| frontend/screens/Submission.jsx:178 | 클릭 확인 | 제출 |
| frontend/screens/Submission.jsx:193 | 클릭 확인 | Runner Bearer 토큰 복사, Base URL 복사, 커밋 SHA 복사, 메모 복사 |
| frontend/screens/Submission.jsx:239 | 클릭 확인 | 토큰 발급, 토큰 재발급 |
| frontend/screens/Submission.jsx:242 | 클릭 확인 | 인증 해제 |
| frontend/screens/Submission.jsx:274 | 클릭 확인 | 평가 종료 |
| frontend/screens/Submission.jsx:301 | 클릭 확인 | 상태 새로고침 |
| frontend/screens/Submission.jsx:60 | 클릭 확인 | 키 저장 |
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
| frontend/screens/workbench/WorkDetail.jsx:100 | 클릭 확인 | 다시 불러오기 |
| frontend/screens/workbench/WorkDetail.jsx:108 | 클릭 확인 | 이전 |
| frontend/screens/workbench/WorkDetail.jsx:111 | 클릭 확인 | 다음 |
| frontend/screens/workbench/WorkDetail.jsx:31 | 클릭 확인 | 실행 취소 |
| frontend/screens/workbench/WorkDetail.jsx:51 | 클릭 확인 | 이전 쪽 |
| frontend/screens/workbench/WorkDetail.jsx:56 | 클릭 확인 | 이동 |
| frontend/screens/workbench/WorkDetail.jsx:57 | 클릭 확인 | 다음 쪽 |
| frontend/screens/workbench/WorkDetail.jsx:90 | 클릭 확인 | 이 결과로 비교 작업 만들기 |
| frontend/screens/workbench/WorkList.jsx:41 | 클릭 확인 | 작업 시작 |
| frontend/screens/workbench/WorkResults.jsx:127 | 클릭 확인 | chunk 청크 1로 이동 |
| frontend/screens/workbench/WorkResults.jsx:93 | 클릭 확인 | 1. 스캐너 커버를 들어 올 · PDF 3쪽 |
