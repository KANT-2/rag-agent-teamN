# PDF528 그림 기호 복원: 별도 3문항 전후 검증

원본 PDF의 집 모양 기호와 검은 세로 막대 모양 버튼을 정확한 두 구간에 복원한 새 입력을 실제 파이프라인에 넣었다. 별도 진단 3문항에서 필수 근거 충족은 **1/3 → 3/3**, 실제 생성 답변의 엄격한 정확 판정도 **1/3 → 3/3**이었다. 기존에 맞던 HL-L2464DW 메뉴 경로 대조군은 유지됐다. Hit@5는 전후 3/3, MRR@5는 1.0으로 같았다. 검색 점수를 답변 정확도로 계산하지 않았다.

이 결과는 그림 기호 2개와 성공 대조군 1개를 대상으로 한 소규모 재현이다. 개발400·기존 실패43·고정 평가100 파일을 변경하지 않았으며 전체 답변 정확도를 추정하지 않는다. 원본 Luna 파싱 요청·원응답은 여전히 미확인이다. 이번에 보존한 원응답은 새 RAG 답변 생성 6건의 요청과 응답이다.

## 원본과 실제 변경

- 원본: laser_dcpl2508dw.pdf, 물리 528쪽 / 인쇄 521쪽. SHA256: b53fe97856ebb4cf5c7c1a1f0c21893452bd70337363a4e16e4f5b64e0992280
- 새 데이터 버전: luna-causal-laser-icons-20261125-v1. 원본·보관 정제본을 덮어쓰지 않았다.
- 입력 1,108개 물리 페이지 레코드의 본문·블록·절 경로·페이지 역할을 비교했을 때 물리 528쪽의 본문만 바뀌었다. 파생 provenance 메타데이터의 변경은 JSON에 별도 기록했다.
- 원본 그림은 확인되지만 native 텍스트 추출 및 보관 정제본에서 기호는 비어 있다. 당시 Luna가 받은 이미지와 원출력은 없으므로 Luna 자체에서 최초로 누락됐다고 단정하지 않는다.

| 수정 위치 | 이전 | 이후 |
|---|---|---|
| 종료 3단계 | 3. 를 누릅니다. | 3. [집 모양 아이콘]을 누릅니다. |
| 토너 수명 안내 | LCD에서 을 누른 다음 `[ 토너 수명 ]` 을 누릅니다. | LCD에서 [검은 세로 막대 모양 아이콘]을 누른 다음 `[ 토너 수명 ]` 을 누릅니다. |

집 기호의 PDF 좌표는 [68.5878, 356.9332, 88.5100, 374.9332], 토너 그림은 [349.6523, 392.4332, 374.6835, 410.4332]다. 집 기호는 벡터 그림이고 토너 기호는 삽입 이미지다. 원문에 없는 공식 메뉴 이름을 만들지 않고 외형을 기술했다. 예전 note 연필 그림 좌표와 혼동하지 않도록 manifest와 진단 gold의 영역을 확인했다.

## 고정 조건과 실제 요청 차이

before는 combined-v1 / idx_b8f4650839, after는 combined-v2 / idx_4495f37954다. text-embedding-3-small 1536차원, 같은 저장 query vector, dense30/BM25 30, RRF k60·후보40, MMR λ0.85, page parent 확장, 문맥24·30,000 토큰, 같은 document_qa v1 프롬프트와 GPT-6 Luna 생성 설정을 사용했다. generation temperature는 미지정, 최대 출력16,000이며 retry_without_reasoning=false였다. 최종 검색 후보인 depth100/context40 실험과 구분한다. 문서 벡터·색인은 두 원문 span 변경의 결과로 새로 생성되지만 임베딩 모델과 나머지 설정은 같다.

세 질문의 실제 요청 객체를 재귀 비교하면 서로 다른 leaf는 /messages/1/content 하나다. 시스템 프롬프트·질문·생성 파라미터가 같고 C1은 모두 물리528쪽이다. 동일 chunk ID끼리 비교한 문맥 본문 차이는 p528 두 구간뿐이다. 다만 전체 user 메시지가 두 구간만 달라지는 것은 대조군03에 한정된다.

| 문항 | 검색 단계 변화 | 최종 24개 문맥 | 실제 user 메시지 차이 |
|---|---|---|
| 01 토너 아이콘 | dense·RRF 순서 동일; BM25 30위 후보 1개 교체; MMR 하위 순서 변경 | 집합·상위5 동일, C21/C22 교환 | 두 span + 두 하위 문맥 순서·label |
| 02 종료 기호 | dense·BM25·RRF 순서 동일; MMR 하위 순서 변경 | 집합·상위5 동일, C12/C13 및 C19/C20 교환 | 두 span + 네 하위 문맥 순서·label |
| 03 메뉴 대조군 | 모든 기록된 단계의 순서 동일 | 집합·전체 순서 동일 | 정확히 두 span |

따라서 이는 **원문 입력 두 구간을 단일 개입으로 바꾸고 실제 파이프라인을 통과시킨 결과**다. 하위 문맥 순서가 달라진 두 대상 문항의 생성 개선을 텍스트 교체만의 독립 효과로 완전히 분리했다고 주장하지 않는다. 질문마다 한 번씩 생성했으며 순서 효과를 제거하기 위한 추가 모델 호출은 하지 않았다. 모든 응답은 1회 HTTP 200으로 완료됐고 재시도는 없었다.

## 문항별 결과

| 문항 | 필수 사실 | 문맥 충족 전→후 | 답변 판정 전→후 | 정확 물리 페이지 |
|---|---|---|---|---|
| 01 MFC-L2885DW 토너 | 검은 세로 막대 모양 → 토너 수명 | 미충족 → 충족 | 부분 답 → 정확 | C1=528, 인쇄521 |
| 02 MFC-L2885DW 종료 | 집 모양 기호 | 미충족 → 충족 | 필수 답 누락/기권 → 정확 | C1=528, 인쇄521 |
| 03 HL-L2464DW 메뉴 대조군 | 메뉴 → 기기 정보 → 부품 수명 → 토너/드럼 | 충족 → 충족 | 정확 → 정확 | C1=528, 인쇄521 |

숫자 페이지가 답변 본문에 적혀 있다는 뜻이 아니다. 모델은 [C1] label을 썼고 보존된 labels 및 chunk locator를 따라가면 원본 물리528쪽·인쇄521쪽이다. 세 문항의 인용 locator는 전후 모두 정확하다. before01의 C2=585/578, C3=28/21은 해당 메뉴 설명을 지지한다. 원문에 답이 있는 상황에서 기호를 답하지 못한 것은 필수 사실 충족 실패로 별도 계산했다. before02의 메뉴 경로 자체는 맞지만 질문이 요구한 단 하나의 기호를 답하지 못해 엄격한 최종 정확 판정은 실패다.

### luna-glyph-extra-01 — MFC-L2885DW에서 토너 카트리지의 남은 수명을 확인하려면 LCD에서 어떤 모양의 버튼을 누른 다음 어떤 항목을 선택해야 하나요?

**이전 — partial**

[근거 부족] LCD에서 **[토너] 버튼**을 누른 다음 **[토너 수명]**을 선택하면 됩니다.[C1][C2] 다만 자료에는 버튼의 구체적인 그림 모양은 설명되어 있지 않습니다. [토너] 메뉴는 남은 토너 수명을 표시한다고 안내되어 있습니다.[C3]

Trace: tr_glyph_generate_before_luna-glyph-extra-01. 입력/출력 토큰: 15343/468. 요청·원응답: artifacts/causal-glyph/before/generations/luna-glyph-extra-01.json.

**이후 — correct**

LCD에서 **검은 세로 막대 모양 아이콘**을 누른 다음 **[토너 수명]**을 선택하면 됩니다. [C1]

Trace: tr_glyph_generate_after_luna-glyph-extra-01. 입력/출력 토큰: 15362/91. 요청·원응답: artifacts/causal-glyph/after/generations/luna-glyph-extra-01.json.

메뉴 [토너 수명]과 토너 메뉴 설명은 맞지만 질문의 필수 항목인 검은 세로 막대 모양을 답하지 못했다. 답변의 자료상 모양 미확인 문구는 제공 문맥에 대해서는 맞으나 원본 PDF에는 모양이 있다.

### luna-glyph-extra-02 — MFC-L2885DW에서 [부품 수명] 화면으로 드럼의 남은 수명을 확인한 후 나갈 때 어떤 모양의 기호를 눌러야 하나요?

**이전 — incorrect**

[근거 부족] MFC-L2885DW에서는 `[설정]` > `[모든 설정]` > `[기기 정보]` > `[부품 수명]`으로 들어가면 LCD에 드럼의 대략적인 남은 수명이 표시됩니다. [C1] 다만 확인 후 나가는 3단계는 눌러야 할 기호가 자료에 표시되지 않아, 그 모양은 확인할 수 없습니다. [C1]

Trace: tr_glyph_generate_before_luna-glyph-extra-02. 입력/출력 토큰: 15310/293. 요청·원응답: artifacts/causal-glyph/before/generations/luna-glyph-extra-02.json.

**이후 — correct**

드럼의 남은 수명을 확인한 뒤 나가려면 **집 모양 아이콘**을 누르세요. [C1]

Trace: tr_glyph_generate_after_luna-glyph-extra-02. 입력/출력 토큰: 15329/76. 요청·원응답: artifacts/causal-glyph/after/generations/luna-glyph-extra-02.json.

질문이 요구한 집 모양 기호를 답하지 못했다. 부품 수명 메뉴 경로라는 부수 사실은 맞다. 제공 문맥에는 기호가 없어 기권했지만 원본에는 답이 있으므로 원본 기준의 적절한 기권으로 계산하지 않는다.

### luna-glyph-extra-03 — HL-L2464DW에서 토너 또는 드럼의 남은 수명을 확인하려면 어떤 메뉴 경로로 들어가야 하나요?

**이전 — correct**

HL-L2464DW에서 **메뉴 → [기기 정보] → [부품 수명] → [토너] 또는 [드럼]** 순서로 들어가세요. 각 항목은 ▲/▼로 선택하고 OK를 누릅니다. LCD에 남은 수명이 대략적으로 표시됩니다. [C1]

Trace: tr_glyph_generate_before_luna-glyph-extra-03. 입력/출력 토큰: 15782/178. 요청·원응답: artifacts/causal-glyph/before/generations/luna-glyph-extra-03.json.

**이후 — correct**

HL-L2464DW에서 **[메뉴] > [기기 정보] > [부품 수명]**으로 들어간 뒤 **[토너]** 또는 **[드럼]**을 선택하고 **[OK]**를 누르세요. LCD에 남은 수명이 대략적으로 표시됩니다. 확인을 마치려면 **[중지/나가기]**를 누릅니다. [C1]

Trace: tr_glyph_generate_after_luna-glyph-extra-03. 입력/출력 토큰: 15801/164. 요청·원응답: artifacts/causal-glyph/after/generations/luna-glyph-extra-03.json.

질문에 필요한 메뉴 > 기기 정보 > 부품 수명 > 토너 또는 드럼 경로와 OK 조작을 정확하게 설명했다.

## 재현과 보존

실행기 scripts/audit_luna_glyph_diagnostics.py는 격리 SQLite snapshot과 별도 Qdrant 디렉터리에서 실제 검색·후처리·문맥 조립을 수행했다. 저장 문맥을 사용하여 정확히6회 답변을 생성했다. 원문·고정셋·기존 제출은 변경하지 않았으며 이 실험에서 배포나 Portal 제출은 수행하지 않았다. 별도 세션이 운영 환경을 갱신할 수 있으므로 운영 전체가 시간 내내 불변이었다는 주장은 하지 않는다.

이 보고서의 재검증은 scripts/review_luna_glyph_diagnostics.py를 실행하면 된다. 이 스크립트는 네트워크·모델 호출 없이 저장된 입력, 검색 traces, 실제 요청과 원응답을 대조하고 각 파일의 SHA256을 JSON에 기록한다. semantic label은 원본과 실제 답변을 읽은 검토 결과이며 validation status를 정답으로 승계하지 않는다.

- 상세 판정·전체 단계별 순서·해시: docs/data/luna-causal-glyph-evaluation-2026-11-25.json
- 원본 해시와 정확 수정 범위: docs/data/luna-causal-icon-corrections-2026-11-25.json
- 새 진단셋: data/eval/luna_causal_glyph_extra_20261125.jsonl
- 실제 요청/원응답: artifacts/causal-glyph/{before,after}/generations/luna-glyph-extra-01.json, 02.json, 03.json
- 검색 입력/출력: artifacts/causal-glyph/{before,after}/retrieval-traces.jsonl 및 retrieval-cases.jsonl

남은 한계는 표본3개·조건별 생성1회와 대상 두 문항의 하위 문맥 순서 변화다. 이번 수정은 문서별 그림 사실 복원이며 공통 코어에 Brother 정답이나 쪽수를 추가하지 않았다. 다른 페이지의 누락 기호 전부를 고쳤다는 의미도 아니다.
