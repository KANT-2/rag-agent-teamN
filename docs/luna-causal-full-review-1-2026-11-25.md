# Brother RAG 실제 답변 전수 검토: packet 1

검토일: 2026-11-25. 30개 고유 질문의 64개 run을 모두 직접 읽고 원본 PDF의 물리 페이지와 대조했다. 기존 status나 이전 감사 판정은 정답으로 승계하지 않았다.

## 범위와 판정

- 실제 OpenAI 답변 44개: correct 18, partial 2, incorrect 18, appropriate_abstention 6.
- Mock 20개: 모두 질문 필수 사실을 답하지 못한 incorrect이며, 실제 LLM 정확도 분모에서 제외한다.
- 서로 다른 index/config의 과거 기록 집계다. 통제된 전후 실험의 답변 정확도나 검색 Hit@5와 합치지 않는다.
- correct는 질문의 필수 항목을 모두 충족하고 제시한 사실이 원문에 의해 지지됨을 뜻한다. 질문 밖 모든 메뉴 세부를 쓰지 않았다는 이유로 실패 처리하지 않는다.
- partial은 필요한 여러 항목 중 일부만 맞게 답한 경우, incorrect는 원문 답이 있는데 기권하거나 필수 사실을 잘못 답한 경우다. 기권은 최종 문맥만 놓고 정직할 수 있어도 전체 RAG 결과로는 실패일 수 있다.
- 적절한 기권은 전체 4PDF 1,108물리쪽의 텍스트 검색과 관련 사양/모바일 절 검토 범위에 한정한다. 1,108쪽의 이미지 모두를 본 것은 아니다.
- 고정 평가100 본문/답안은 열지 않았다. root가 만든 제외 해시로 패킷이 겹치지 않음을 검증했다.
- 원본 Luna 요청/원출력은 미확인이다. 저장 정제본, 애플리케이션 입력, 이번 재구성본을 같은 것으로 취급하지 않는다.

## 주요 발견

1. 드럼 수명 답변 tr_20261123093806_d937c789는 사실상 맞지만, C1은 드럼행이 있는 물리631 대신 복합 청크 첫 페이지630을 인용한다. C2의514는 정확하다. 출력량15,000을 페이지번호0으로 읽는 검증기의 별도 오탐도 있다.
2. 동보전송 답변 tr_20261123093732_b69841bc는260/250위치를 맞추지만 물리626의 행을625로 인용한다.
3. 팩스 메모리400/500 답변 tr_20261123093854_4043858f는 사실과 물리626 인용이 모두 맞다. 상태 page_mismatch는 출력량을 페이지번호로 읽은 검증 오류다.
4. 주소록200위치가 누락된 partial은 BM2517위 사양 청크가 융합 문맥으로 오지 않은 경우다. 정렬이 누락된 partial은 정렬 절142가 융합6위로 최종5개 문맥에서 제외된 경우다.
5. 한국 MFC-L2805DW 인박스 토너3,000페이지는 원본630에 있다. 인박스 라벨/한국제외1,200행과 한국3,000행이 다른 청크로 나뉜 continuation과 생성 행 선택 실패를 함께 기록한다. 이 run은 pymupdf4llm 기반이므로 직접 Luna 파싱 실패라고 부르지 않는다.
6. 작은 청크에 페이지 제목/모델 헤더만 들어가 실제 조작 단계가 최종 문맥에서 빠진 경우가 있다. 반대로 온전한 근거가 dense1위라도 융합6위가 되어 빠진 경우도 있다. 물리 페이지 hit만으로 근거 충족을 판정하면 둘을 놓친다.

## 별도 파싱 충실도 문제와 보류 범위

원본 laser528의 토너 그림 버튼은 bbox [349.6523,392.4332,374.6835,410.4332]에, Home 아이콘은 [68.5878,356.9332,88.5100,374.9332]에 있다. PDF 렌더에서 확인했지만 native text와 저장 정제본은 각각 “LCD에서 을 누른 다음 [토너 수명]” 및 “3. 를 누릅니다.”로 기호가 없다. 당시 어떤 이미지가 Luna에 입력됐는지 미확인이므로 모델 원출력에서 삭제됐다고 확정할 수 없다. 실제 답변은 “LCD의 해당 화면 버튼”이라고 되어 식별성이 약하다. 요청한 화면 비교 자체는 맞아 correct로 두고, 기호 손실은 별도 이슈다.

동일 저장 객체의 section_path도 원문과 다르다. p528은 “일반 유지보수 > 남은 부품 수명 확인”이 원문인데 “일반 유지보수 > 제품 청소 > 용지 픽업 롤러 청소”로 저장되었다. p549 본문은 “기지국 ID 설정”인데 절 경로는 “LCD 백라이트 On 유지 시간 변경”이다. p64 보안 인쇄도 이전 양면 인쇄 절, p138 확대/축소도 이전 양면 복사 절 경로를 물려받는다. 최초 관측 위치는 archived saved-cleaned object의 metadata이며 원래 Luna 내부 결과는 미확인이다.

현재 combined-v1 입력도 별도로 대조했다. p528/549/64/138의 절 경로와 WLAN258의 DCP 모델 헤더는 reconstructed parent에서 이미 복구되어 현재 입력에 보존된다. 이 역사적 문제를 새 수정으로 다시 세지 않는다. WLAN258은 본문이 복구된 현재에도 audit-34의 검색 후보와 문맥에서 빠져, 별도 검색 설정 인과 실험 대상으로 넘겼다. p528의 토너 그림 버튼 누락만 현재 본문에 남는다. 이 기호는 원본 이미지에 기반한 접근성 대체문구의 좁은 데이터 수정으로 별도 준비하며, 검색 깊이 실험과 섞지 않는다.

## 질문별 실제 답변과 근거

### trace-question-002 — DCP-L2640DW 드럼 유니트의 대략적인 수명은 몇 페이지입니까?

DCP-L2640DW 드럼 수명은 약 15,000페이지. 작업당 1페이지(A4/Letter 단면) 기준이고 실제 수명은 온도·습도·용지·토너 등에 따라 달라진다.

원본: laser_dcpl2508dw.pdf 물리631 (인쇄624), laser_dcpl2508dw.pdf 물리514 (인쇄507)。

#### tr_20261123093806_d937c789

- run_id: run_20261123093806_001ece18
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: validation; 인용 판정: mixed
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> DCP-L2640DW 드럼 유니트의 대략적인 수명은 약 15,000페이지입니다. 실제 수명은 사용 환경과 용지 종류 등 여러 요인에 따라 달라질 수 있습니다. [C1][C2]

검토: 15,000페이지와 사용 조건에 따른 변동 설명은 원문과 일치한다. C1은 630~631 복합 청크의 첫 페이지 630을 반환하지만 해당 드럼행은 631에 있고 C2 514는 정확하다. 검증기는 출력량 15,000페이지를 페이지 번호 0으로 읽어 별도의 거짓 page_mismatch도 냈다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chuc58d2d-01120 | 630 | 631 | inaccurate |
| laser_dcpl2508dw-chuc58d2d-00854 | 514 | 514 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631], 2위 laser_dcpl2508dw-chuc58d2d-00854 [514] / post_retrieval: 1위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631], 2위 laser_dcpl2508dw-chuc58d2d-00854 [514] / dense: 1위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631], 8위 laser_dcpl2508dw-chuc58d2d-00854 [514] / bm25: 1위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631], 7위 laser_dcpl2508dw-chuc58d2d-00854 [514], 12위 laser_dcpl2508dw-chuc58d2d-00853 [513, 514], 29위 laser_dcpl2508dw-chuc58d2d-00855 [514] / first_stage: 1위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631], 2위 laser_dcpl2508dw-chuc58d2d-00854 [514]

### trace-question-005 — HL-L2464DW를 오래 켜 두면 가장 깊은 절전 상태로 들어가는데, 그때 화면에는 뭐라고 나오나요?

HL-L2464DW의 최대 절전 LCD 표시는 [최대 절전]이다. 터치패널 모델 행의 LCD 꺼짐/LED 점멸과 구별해야 한다.

원본: laser_dcpl2508dw.pdf 물리542 (인쇄535)。

#### tr_20261124093157_5265ae4e

- run_id: run_20261124093157_9574675d
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 최대 절전 모드에 대하여 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: LCD [최대 절전] 표시

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00492 | 542 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00492 [542] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00492 [542] / dense: 6위 laser_dcpl2508dw-chufbe614-00492 [542] / bm25: 7위 laser_dcpl2508dw-chufbe614-00492 [542]

#### tr_20261124093159_b0ebee35

- run_id: run_20261124093159_251215f4
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 최대 절전 모드에 대하여 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: LCD [최대 절전] 표시

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00492 | 542 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00492 [542] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00492 [542] / dense: 5위 laser_dcpl2508dw-chufbe614-00492 [542] / bm25: 7위 laser_dcpl2508dw-chufbe614-00492 [542]

#### tr_20261124100426_95f7da4a

- run_id: run_20261124100426_ac6d34b8
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> HL-L2464DW가 최대 절전 모드일 때 LCD에는 **[최대 절전]**이라고 표시됩니다. [C1]

검토: 원본 모델 행에 맞춰 LCD [최대 절전]을 답했다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00492 | 542 | 542 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00492 [542] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00492 [542] / dense: 6위 laser_dcpl2508dw-chufbe614-00492 [542] / bm25: 7위 laser_dcpl2508dw-chufbe614-00492 [542]

### trace-question-008 — MFC-L2885DW로 양면 원본을 자동으로 양면 팩스 송신할 수 있습니까? 가능하다면 이때 사용하는 급지 장치에는 원본을 최대 몇 매까지 넣을 수 있습니까?

MFC-L2885DW는 ADF에서 양면 팩스 송신을 지원하며 긴쪽/짧은쪽 양면 스캔을 선택한다. ADF는 표준 80 g/m² 최대 50매.

원본: laser_dcpl2508dw.pdf 물리154 (인쇄147), laser_dcpl2508dw.pdf 물리52 (인쇄45)。

#### tr_20261123093752_3616514e

- run_id: run_20261123093752_69ac760a
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> 네, MFC-L2885DW는 ADF에서 양면 원본을 팩스로 보낼 수 있습니다. 문서 방향에 맞춰 `[양면 스캔: 긴쪽]` 또는 `[양면 스캔: 짧은쪽]`을 선택하면 됩니다. [C2]
> 
> ADF에는 표준 80 g/m² 용지를 최대 50매까지 넣을 수 있습니다. [C1]

검토: ADF 양면 송신 가능 여부, 긴쪽/짧은쪽 선택 및 80 g/m² 50매가 각각 원문 154와 52에 있다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chuc58d2d-00221 | 154 | 154 | accurate |
| laser_dcpl2508dw-chuc58d2d-00057 | 52 | 52 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chuc58d2d-00057 [52], 2위 laser_dcpl2508dw-chuc58d2d-00221 [154] / post_retrieval: 1위 laser_dcpl2508dw-chuc58d2d-00057 [52], 2위 laser_dcpl2508dw-chuc58d2d-00221 [154] / dense: 1위 laser_dcpl2508dw-chuc58d2d-00221 [154], 2위 laser_dcpl2508dw-chuc58d2d-00057 [52] / bm25: 13위 laser_dcpl2508dw-chuc58d2d-00057 [52], 22위 laser_dcpl2508dw-chuc58d2d-00221 [154] / first_stage: 1위 laser_dcpl2508dw-chuc58d2d-00057 [52], 2위 laser_dcpl2508dw-chuc58d2d-00221 [154]

### trace-question-011 — MFC-L2805DW와 MFC-L2885DW의 팩스 동보 전송 최대 위치 수는 각각 얼마입니까?

동보 전송 위치 수는 MFC-L2805DW 260, MFC-L2885DW 250이다.

원본: laser_dcpl2508dw.pdf 물리626 (인쇄619)。

#### tr_20261123093732_b69841bc

- run_id: run_20261123093732_ca484e9a
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: validation; 인용 판정: inaccurate
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> - MFC-L2805DW: 최대 260개 위치입니다. [C2]
> - MFC-L2885DW: 최대 250개 위치입니다. [C2]

검토: 모델별 260/250 위치 수는 정확하다. 인용된 복합 청크는 625~626이지만 두 동보전송 수치는 물리626에 있으므로 인용625는 부정확하다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chuc58d2d-01104 | 625 | 626 | inaccurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 2위 laser_dcpl2508dw-chuc58d2d-01104 [625, 626] / post_retrieval: 2위 laser_dcpl2508dw-chuc58d2d-01104 [625, 626] / dense: 5위 laser_dcpl2508dw-chuc58d2d-01104 [625, 626] / bm25: 9위 laser_dcpl2508dw-chuc58d2d-01104 [625, 626] / first_stage: 2위 laser_dcpl2508dw-chuc58d2d-01104 [625, 626]

### trace-question-014 — MFC-L2805DW의 스테이션 ID(보내는 팩스 머리글에 찍히는 이름)는 최대 몇 자까지 입력할 수 있나요?

MFC-L2805DW 스테이션 ID 이름은 최대 20자. 팩스 번호·전화 번호 최대 20자리와 별개 행이다.

원본: laser_dcpl2508dw.pdf 물리549 (인쇄542)。

#### tr_20261124091519_6f2413aa

- run_id: run_20261124091519_62843480
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_citation
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> [근거 부족] 제공된 근거에는 MFC-L2805DW의 스테이션 ID 최대 입력 글자 수가 포함되어 있지 않아 확인할 수 없습니다.

검토: 이름 최대20자가 저장 정제본549에 보존되어 있지만 dense/BM25 후보와 최종 문맥에 해당 페이지가 없다. 응답은 최종문맥에 한정한 정직한 기권일 수 있으나 코퍼스 질문에 대한 결과는 불충족이다.

미충족 필수 사실: 스테이션 ID 이름 최대 20자

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): 검색/최종 문맥에서 관련 물리 페이지 후보 없음

#### tr_20261124094334_c5f26bfa

- run_id: run_20261124094334_4bdbbd3f
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> MFC-L2805DW의 스테이션 ID 이름은 최대 20자까지 입력할 수 있습니다. [C2]

검토: 최대20자라는 이름 제한을 정확히 답하고 물리549를 인용했다. 청크 section_title이 이전 절인 LCD 백라이트 제목인 문제는 별도 남아 있다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00498 | 549 | 549 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 2위 laser_dcpl2508dw-chufbe614-00498 [549, 550] / post_retrieval: 2위 laser_dcpl2508dw-chufbe614-00498 [549, 550] / dense: 8위 laser_dcpl2508dw-chufbe614-00498 [549, 550] / bm25: 1위 laser_dcpl2508dw-chufbe614-00498 [549, 550]

### trace-question-017 — HL-L2464DW와 MFC-L2885DW에서 토너와 드럼을 얼마나 더 쓸 수 있는지 확인하는 화면은 어떻게 다르게 나오나요?

HL-L2464DW는 메뉴>기기 정보>부품 수명에서 토너/드럼을 선택한다. MFC-L2885DW는 설정>모든 설정>기기 정보>부품 수명에서 드럼을 표시하고, 토너 잔량 그림 버튼>[토너 수명]에서 토너 수명을 표시한다.

원본: laser_dcpl2508dw.pdf 물리528 (인쇄521)。

#### tr_20261124091657_f425d85f

- run_id: run_20261124091657_fc6ed7df
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_support_for_complete_answer
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> [근거 부족] 제공된 근거의 제어판 개요에는 홈 화면 설명만 있으며, 두 모델의 토너·드럼 잔량 확인 화면이나 표시 차이는 확인할 수 없습니다. [C3]

검토: 토너/드럼 확인 절528이 두 검색 후보와 최종 문맥에 없다. 제어판 개요22만으로 기권했다.

미충족 필수 사실: HL 토너/드럼 선택 화면; MFC 부품 수명은 드럼 표시; MFC 토너는 별도 토너 수명 화면

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chua077c7-00152 | 22 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): 검색/최종 문맥에서 관련 물리 페이지 후보 없음

#### tr_20261124094446_ea576dc2

- run_id: run_20261124094446_7337c8d9
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> - **HL-L2464DW:** `메뉴` > `[기기 정보]` > `[부품 수명]`으로 이동한 뒤 `[토너]` 또는 `[드럼]`을 선택하면, LCD에 해당 부품의 남은 수명이 대략적으로 표시됩니다. [C3]
> - **MFC-L2885DW:** `[설정]` > `[모든 설정]` > `[기기 정보]` > `[부품 수명]`으로 이동하면 드럼의 남은 수명이 대략적으로 표시됩니다. 토너 수명은 LCD의 해당 화면 버튼을 누른 뒤 `[토너 수명]`을 선택해 확인합니다. [C3]

검토: 두 모델의 토너/드럼 화면 차이는 모두 맞다. 다만 원문의 토너 그림 버튼이 저장 텍스트에서 빠져 답변은 LCD의 해당 화면 버튼이라고만 썼다. 질문 필수 비교는 충족하므로 correct, 버튼 식별성 손실은 별도 파싱 충실도 문제로 기록한다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00479 | 528 | 528 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 3위 laser_dcpl2508dw-chufbe614-00479 [528] / post_retrieval: 3위 laser_dcpl2508dw-chufbe614-00479 [528] / dense: 3위 laser_dcpl2508dw-chufbe614-00479 [528] / bm25: 23위 laser_dcpl2508dw-chufbe614-00479 [528]

### trace-question-020 — MFC-L2885DW의 팩스 주소록에는 최대 몇 개의 위치를 저장할 수 있고, 그룹은 최대 몇 개까지 만들 수 있습니까?

MFC-L2885DW 팩스 주소록은 200위치, 그룹은 최대 20개이다. 동보 전송 250위치와 주소록 저장 한도는 서로 다르다.

원본: laser_dcpl2508dw.pdf 물리625 (인쇄618), laser_dcpl2508dw.pdf 물리626 (인쇄619), laser_dcpl2508dw.pdf 물리223 (인쇄216)。

#### tr_20261123093910_27f8a661

- run_id: run_20261123093910_a874c15d
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: partial; 최초 손상/탈락 단계: retrieval; 인용 판정: accurate_for_answered_parts
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> [근거 부족] MFC-L2885DW의 주소록에 저장할 수 있는 전체 위치 수는 제공된 근거에서 확인할 수 없습니다. 동보 전송 시 최대 250개 번호를 사용할 수 있다는 내용은 주소록 저장 한도가 아니라 동보 전송 한도입니다. [C2]
> 
> 그룹은 최대 20개까지 만들 수 있습니다. [C1]

검토: 주소록200/그룹20 중 그룹20만 답했다. 200이 든 625~626 사양 청크는 BM25 17위에 있으나 융합/최종 문맥에 없다. 250 동보전송과 주소록 저장량을 혼동하지 않은 점은 맞다.

미충족 필수 사실: 주소록 200위치

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chuc58d2d-00227 | 157 | 157 | accurate_for_answered_parts |
| laser_dcpl2508dw-chuc58d2d-00338 | 223 | 223 | accurate_for_answered_parts |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chuc58d2d-00338 [223], 4위 laser_dcpl2508dw-chuc58d2d-00340 [223, 224], 5위 laser_dcpl2508dw-chuc58d2d-00339 [223] / post_retrieval: 1위 laser_dcpl2508dw-chuc58d2d-00338 [223], 4위 laser_dcpl2508dw-chuc58d2d-00340 [223, 224], 5위 laser_dcpl2508dw-chuc58d2d-00339 [223] / dense: 1위 laser_dcpl2508dw-chuc58d2d-00338 [223], 2위 laser_dcpl2508dw-chuc58d2d-00339 [223], 7위 laser_dcpl2508dw-chuc58d2d-00340 [223, 224] / bm25: 1위 laser_dcpl2508dw-chuc58d2d-00338 [223], 12위 laser_dcpl2508dw-chuc58d2d-00340 [223, 224], 17위 laser_dcpl2508dw-chuc58d2d-01104 [625, 626], 29위 laser_dcpl2508dw-chuc58d2d-00339 [223] / first_stage: 1위 laser_dcpl2508dw-chuc58d2d-00338 [223], 4위 laser_dcpl2508dw-chuc58d2d-00340 [223, 224], 5위 laser_dcpl2508dw-chuc58d2d-00339 [223]

### trace-question-023 — MFC-T930DW로 인쇄할 때 페이지당 CO2(탄소) 배출량은 몇 g입니까?

제공 PDF 사양에는 소비 전력·용지·인쇄 사양이 있지만 페이지당 CO2 배출량(g)은 확인되지 않았다. 전체 4PDF 텍스트 검색 범위에 한정한 부재 판정이다.

원본: inkjet_dcpt830dw.pdf 물리456 (인쇄450), inkjet_dcpt830dw.pdf 물리459 (인쇄453), inkjet_dcpt830dw.pdf 물리460 (인쇄454), inkjet_dcpt830dw.pdf 물리461 (인쇄455)。

#### tr_20261124091831_e4bdbfcf

- run_id: run_20261124091831_9bae18bf
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: appropriate_abstention; 최초 손상/탈락 단계: absence; 인용 판정: not_proof_of_absence
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> [근거 부족]
> 제공된 근거에는 MFC-T930DW의 페이지당 CO₂ 배출량(g) 수치가 없어 확인할 수 없습니다. [C4]

검토: 페이지당CO2 배출량은 네 PDF 전체 텍스트 및 관련 사양 검토에서 확인되지 않았다. 소비 전력으로 배출량을 만들어내지 않은 기권은 적절하다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chua077c7-03201 | 459 |  | not_proof_of_absence |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 2위 inkjet_dcpt830dw-chua077c7-03216 [460], 4위 inkjet_dcpt830dw-chua077c7-03201 [459] / post_retrieval: 2위 inkjet_dcpt830dw-chua077c7-03216 [460], 4위 inkjet_dcpt830dw-chua077c7-03201 [459], 8위 inkjet_dcpt830dw-chua077c7-03191 [456] / dense: 3위 inkjet_dcpt830dw-chua077c7-03216 [460], 4위 inkjet_dcpt830dw-chua077c7-03201 [459], 8위 inkjet_dcpt830dw-chua077c7-03191 [456] / bm25: 3위 inkjet_dcpt830dw-chua077c7-03240 [461], 4위 inkjet_dcpt830dw-chua077c7-03216 [460], 14위 inkjet_dcpt830dw-chua077c7-03233 [460]

#### tr_20261124094559_52740776

- run_id: run_20261124094559_09b92b99
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: appropriate_abstention; 최초 손상/탈락 단계: absence; 인용 판정: not_proof_of_absence
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 MFC-T930DW 근거에는 페이지당 CO₂ 배출량 정보가 없어 몇 g인지 확인할 수 없습니다. [C1][C3]

검토: 같은 질문의 별도 실제 답변도 CO2 수치를 만들지 않았다. 인용460/461의 사양에는 그 값이 없다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00415 | 460 |  | not_proof_of_absence |
| inkjet_dcpt830dw-chufbe614-00416 | 461 |  | not_proof_of_absence |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 inkjet_dcpt830dw-chufbe614-00415 [460], 3위 inkjet_dcpt830dw-chufbe614-00416 [461] / post_retrieval: 1위 inkjet_dcpt830dw-chufbe614-00415 [460], 3위 inkjet_dcpt830dw-chufbe614-00416 [461] / dense: 1위 inkjet_dcpt830dw-chufbe614-00415 [460], 8위 inkjet_dcpt830dw-chufbe614-00414 [459], 10위 inkjet_dcpt830dw-chufbe614-00416 [461], 16위 inkjet_dcpt830dw-chufbe614-00411 [456] / bm25: 4위 inkjet_dcpt830dw-chufbe614-00415 [460], 9위 inkjet_dcpt830dw-chufbe614-00416 [461]

### trace-question-026 — DCP-T830DW와 MFC-T930DW의 대기 모드 소비 전력은 각각 약 몇 W입니까?

대기 소비 전력은 DCP-T830DW 약 3.0W, MFC-T930DW 약 3.5W이다.

원본: inkjet_dcpt830dw.pdf 물리456 (인쇄450)。

#### tr_20261123093907_74b8b6a9

- run_id: run_20261123093907_a0b4b000
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> - DCP-T830DW: 대기 모드에서 약 3.0W입니다. [C1]
> - MFC-T930DW: 대기 모드에서 약 3.5W입니다. [C1]

검토: 원문 표의 DCP-T830/835 대기3.0W와 MFC-T930/935 대기3.5W 행을 정확하게 구별했다. 원문 표 렌더도 확인했다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chuc58d2d-00723 | 456 | 456 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 inkjet_dcpt830dw-chuc58d2d-00723 [456], 3위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458] / post_retrieval: 1위 inkjet_dcpt830dw-chuc58d2d-00723 [456], 3위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458] / dense: 1위 inkjet_dcpt830dw-chuc58d2d-00723 [456], 3위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458] / bm25: 3위 inkjet_dcpt830dw-chuc58d2d-00723 [456], 14위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458] / first_stage: 1위 inkjet_dcpt830dw-chuc58d2d-00723 [456], 2위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458]

### trace-question-029 — DCP-L2605DW에서 토너를 아껴 쓰는 기능을 켜려고 합니다. 메뉴에서 일반 설정을 고른 뒤 어디로 들어가야 하나요?

DCP-L2605DW는 일반 설정>환경보호>토너 절약>[설정]으로 켠다.

원본: laser_dcpl2508dw.pdf 물리552 (인쇄545)。

#### tr_20261124093217_ebbfc786

- run_id: run_20261124093217_d08a61c3
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 토너 소모 줄이기 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 환경보호; 토너 절약; 설정

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00500 | 552 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / dense: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / bm25: 4위 laser_dcpl2508dw-chufbe614-00500 [552]

#### tr_20261124093219_ea584de1

- run_id: run_20261124093219_dbe84cc7
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 토너 소모 줄이기 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 환경보호; 토너 절약; 설정

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00500 | 552 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / dense: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / bm25: 4위 laser_dcpl2508dw-chufbe614-00500 [552]

#### tr_20261124100502_97ba80db

- run_id: run_20261124100502_10f215e4
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> `[일반 설정]`에서 `[환경보호]`를 선택하고 OK를 누르세요. 이어서 `[토너 절약]`을 선택한 뒤 `[설정]`을 고르고 OK를 누르면 켜집니다. 마지막으로 중지/나가기를 누르세요. [C1]

검토: 일반 설정 다음 환경보호>토너 절약>설정 경로와 종료가 원문552에 맞는다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00500 | 552 | 552 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / dense: 1위 laser_dcpl2508dw-chufbe614-00500 [552] / bm25: 4위 laser_dcpl2508dw-chufbe614-00500 [552]

### trace-question-032 — DCP-L2605DW의 수동 공급 슬롯에 종이를 넣으면 기기가 어떤 모드로 바뀌나요?

DCP-L2605DW의 수동 공급 슬롯에 용지를 넣으면 수동 급지 모드가 자동으로 켜진다.

원본: laser_dcpl2508dw.pdf 물리44 (인쇄37), laser_dcpl2508dw.pdf 물리74 (인쇄67)。

#### tr_20261124091515_87231b3d

- run_id: run_20261124091515_bad1a20d
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> DCP-L2605DW의 수동 공급 슬롯에 용지를 넣으면 수동 급지 모드가 자동으로 켜집니다. [C1]

검토: 물리74에 수동 공급 슬롯 적재 시 수동 급지 모드 자동 활성화가 명시되어 있다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chua077c7-00451 | 74 | 74 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chua077c7-00451 [74] / post_retrieval: 1위 laser_dcpl2508dw-chua077c7-00451 [74] / dense: 8위 laser_dcpl2508dw-chua077c7-00451 [74] / bm25: 3위 laser_dcpl2508dw-chua077c7-00267 [44], 4위 laser_dcpl2508dw-chua077c7-00451 [74], 6위 laser_dcpl2508dw-chua077c7-00271 [44], 16위 laser_dcpl2508dw-chua077c7-00268 [44], 18위 laser_dcpl2508dw-chua077c7-00455 [74], 20위 laser_dcpl2508dw-chua077c7-00270 [44], 23위 laser_dcpl2508dw-chua077c7-00453 [74], 24위 laser_dcpl2508dw-chua077c7-00265 [44], 25위 laser_dcpl2508dw-chua077c7-00269 [44], 30위 laser_dcpl2508dw-chua077c7-00272 [44]

#### tr_20261124094328_642abbb5

- run_id: run_20261124094328_a39e075b
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> 수동 공급 슬롯에 용지를 넣으면 기기의 **수동 급지 모드가 자동으로 켜집니다.** [C1]

검토: 같은 사실이 물리44에도 명시되어 있으므로 다른 페이지 인용도 정확하다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00032 | 44 | 44 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00032 [44] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00032 [44] / dense: 18위 laser_dcpl2508dw-chufbe614-00032 [44] / bm25: 1위 laser_dcpl2508dw-chufbe614-00032 [44], 3위 laser_dcpl2508dw-chufbe614-00056 [74]

### trace-question-035 — DCP-L2640DW 위쪽 자동 급지기에 원고를 넣을 때, 폭이 몇 mm부터 몇 mm까지인 종이를 쓸 수 있나요?

DCP-L2640DW ADF 원고 폭은 105~215.9 mm이다.

원본: laser_dcpl2508dw.pdf 물리52 (인쇄45)。

#### tr_20261124093204_825a7d9f

- run_id: run_20261124093204_8a06db96
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 자동 문서 공급장치(ADF)에 문서를 넣습니다. [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 105~215.9 mm

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00038 | 52 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / dense: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / bm25: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53]

#### tr_20261124093204_19338061

- run_id: run_20261124093204_a0cd9e8c
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 자동 문서 공급장치(ADF)에 문서를 넣습니다. [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 105~215.9 mm

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00038 | 52 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / dense: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / bm25: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53]

#### tr_20261124100439_3c49f208

- run_id: run_20261124100439_2566f350
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> DCP-L2640DW의 ADF에 넣을 수 있는 원고 너비는 **105~215.9 mm**입니다. [C1]

검토: 원문52의 지원 원고 폭105~215.9mm와 모델 범위가 맞다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00038 | 52 | 52 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / dense: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / bm25: 1위 laser_dcpl2508dw-chufbe614-00038 [52, 53]

### trace-question-038 — 한국에서 판매되는 MFC-L2805DW에 기본 제공되는 인박스 토너의 대략적인 수명은 몇 페이지입니까?

기타 국가 표의 인박스 토너 묶음에서 한국 MFC-L2805DW는 약 3,000페이지이다. 약 1,200페이지 행은 이 모델에 대해 한국 제외라는 조건이 있다.

원본: laser_dcpl2508dw.pdf 물리630 (인쇄623)。

#### tr_20261123093814_3abf80de

- run_id: run_20261123093814_cc3c6548
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: mixed; 인용 판정: no_support_for_complete_answer
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> [근거 부족] 제공된 근거에는 MFC-L2805DW 인박스 토너가 약 1,200페이지라고 되어 있지만, 그 수치는 한국을 제외한 경우에만 적용됩니다. 한국 판매 제품의 인박스 토너 수명은 확인할 수 없습니다. [C2]

검토: 물리630 한국 MFC-L2805DW 인박스3,000행을 놓쳤다. C2는 인박스 항목과1,200 한국제외 행을 담고 C3는 빈 첫 셀로 시작하는3,000 한국행을 담는다. 같은 표 continuation의 라벨/모델 결속이 약해진 청킹과 생성의 행 선택 실패가 함께 관측된다. 이 run은 pymupdf4llm 기반 idx_db61f86ea3로 직접 Luna 파싱 원인으로 돌릴 수 없다.

미충족 필수 사실: 한국 MFC-L2805DW 인박스 토너 약 3,000페이지

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chuc58d2d-01119 | 630 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chuc58d2d-01118 [630], 2위 laser_dcpl2508dw-chuc58d2d-01119 [630], 3위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631] / post_retrieval: 1위 laser_dcpl2508dw-chuc58d2d-01118 [630], 2위 laser_dcpl2508dw-chuc58d2d-01119 [630], 3위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631] / dense: 1위 laser_dcpl2508dw-chuc58d2d-01118 [630], 2위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631], 4위 laser_dcpl2508dw-chuc58d2d-01119 [630] / bm25: 1위 laser_dcpl2508dw-chuc58d2d-01119 [630], 3위 laser_dcpl2508dw-chuc58d2d-01118 [630], 9위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631], 15위 laser_dcpl2508dw-chuc58d2d-01117 [630] / first_stage: 1위 laser_dcpl2508dw-chuc58d2d-01118 [630], 2위 laser_dcpl2508dw-chuc58d2d-01119 [630], 3위 laser_dcpl2508dw-chuc58d2d-01120 [630, 631]

### trace-question-041 — DCP-T835DW에 권장되는 A4 무광 잉크젯 용지의 제품 코드는 무엇인가요?

권장 Brother A4 잉크젯(무광택) 용지 품목은 BP60MA이다.

원본: inkjet_dcpt830dw.pdf 물리57 (인쇄51)。

#### tr_20261124091457_632cab0d

- run_id: run_20261124091457_5a134d35
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_support_for_complete_answer
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> [근거 부족]
> 제공된 근거에는 DCP-T835DW에 권장되는 A4 무광 잉크젯 용지의 제품 코드가 나와 있지 않습니다. [C5]
> 확인 가능한 내용은 용지함에 잉크젯 용지를 사용할 수 있고, 지원 중량 범위가 64~200gsm이라는 점입니다. [C5]

검토: 정답 BP60MA 행이 BM25 2위에 있지만 융합 결과와 최종 문맥에서 빠졌다. 추가한64~200gsm 조건은 용지 사양61에 근거가 있지만 제품 코드를 대신하지 못한다.

미충족 필수 사실: A4 무광 잉크젯 BP60MA

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chua077c7-00251 | 61 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): bm25: 2위 inkjet_dcpt830dw-chua077c7-00221 [57], 24위 inkjet_dcpt830dw-chua077c7-00220 [57], 26위 inkjet_dcpt830dw-chua077c7-00219 [57]

#### tr_20261124094311_d6577683

- run_id: run_20261124094311_40ef7bb4
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: context; 인용 판정: no_support_for_complete_answer
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거에는 DCP-T835DW에 권장되는 A4 무광 잉크젯 용지의 제품 코드가 기재되어 있지 않아 확인할 수 없습니다. [C5]

검토: 온전한 권장용지 표57이 BM25 1위/dense16위, 융합6위여서 최종5개 문맥에서 탈락했다. 원문에 답이 없는 경우가 아니다.

미충족 필수 사실: A4 무광 잉크젯 BP60MA

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00049 | 61 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 6위 inkjet_dcpt830dw-chufbe614-00045 [57] / dense: 16위 inkjet_dcpt830dw-chufbe614-00045 [57] / bm25: 1위 inkjet_dcpt830dw-chufbe614-00045 [57]

### trace-question-044 — DCP-T830DW에 리갈 종이를 넣으려고 용지함을 뺄 때마다 종이 크기와 종류를 바꾸라는 안내가 화면에 뜹니다. 이 안내가 안 뜨게 하려면 일반 설정에서 어느 메뉴로 가서 무엇을 해제하나요?

DCP-T830DW 일반 설정>용지함 설정>용지 확인>[해제]로 용지 크기/종류 확인 안내를 끈다.

원본: inkjet_dcpt830dw.pdf 물리55 (인쇄49)。

#### tr_20261124093257_55b2b246

- run_id: run_20261124093257_73fab758
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 용지 확인 설정 변경 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 용지함 설정; 용지 확인; 해제

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00043 | 55 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / post_retrieval: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / dense: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / bm25: 2위 inkjet_dcpt830dw-chufbe614-00043 [55]

#### tr_20261124093258_5e395a2e

- run_id: run_20261124093258_c9e758e2
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 용지 확인 설정 변경 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 용지함 설정; 용지 확인; 해제

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00043 | 55 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / post_retrieval: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / dense: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / bm25: 2위 inkjet_dcpt830dw-chufbe614-00043 [55]

#### tr_20261124100603_f6c6229f

- run_id: run_20261124100603_ddfda993
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> 1. **메뉴**를 누른 뒤 **[일반 설정]**을 선택하고 **OK**를 누릅니다. [C1]
> 2. **[용지함 설정]**을 선택하고 **OK**를 누른 다음, **[용지 확인]**을 선택해 **OK**를 누릅니다. [C1]
> 3. **[해제]**를 선택하고 **OK**를 누른 뒤 **중지/나가기**를 누릅니다. [C1]

검토: DCP-T830DW에 해당하는 용지함 설정 중간 단계와 용지 확인 해제를 원문55대로 안내했다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00043 | 55 | 55 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / post_retrieval: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / dense: 1위 inkjet_dcpt830dw-chufbe614-00043 [55] / bm25: 2위 inkjet_dcpt830dw-chufbe614-00043 [55]

### trace-question-047 — MFC-L2885DW에서 받은 팩스를 앞뒤로 출력하게 해 두면 팩스 크기는 어떻게 처리되나요?

MFC-L2885DW 수신 팩스 양면 인쇄를 켜면 용지함 용지 크기에 맞게 자동 축소한다. A4 60~105 g/m²를 사용하며 자동 축소 비율은 팩스 크기와 용지 크기 설정에 따른다.

원본: laser_dcpl2508dw.pdf 물리178 (인쇄171), laser_dcpl2508dw.pdf 물리177 (인쇄170)。

#### tr_20261124091716_721ee8a4

- run_id: run_20261124091716_b2f756c8
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> 양면 인쇄를 설정하면 수신 팩스는 용지함의 용지 크기에 맞게 자동으로 축소됩니다. 축소율은 팩스 페이지 크기와 용지 크기 설정을 기준으로 계산됩니다. [C1][C2]
> 
> 양면 인쇄에는 A4 크기 용지(60~105 g/m²)를 사용합니다. [C2]

검토: 자동 축소와 축소 비율 기준, A4 60~105g/m²가 각각177/178에 있다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chua077c7-01334 | 177 | 177 | accurate |
| laser_dcpl2508dw-chua077c7-01345 | 178 | 178 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chua077c7-01334 [177], 2위 laser_dcpl2508dw-chua077c7-01345 [178] / post_retrieval: 1위 laser_dcpl2508dw-chua077c7-01334 [177], 2위 laser_dcpl2508dw-chua077c7-01345 [178] / dense: 1위 laser_dcpl2508dw-chua077c7-01345 [178], 2위 laser_dcpl2508dw-chua077c7-01334 [177] / bm25: 6위 laser_dcpl2508dw-chua077c7-01334 [177], 9위 laser_dcpl2508dw-chua077c7-01346 [178], 11위 laser_dcpl2508dw-chua077c7-01355 [178], 12위 laser_dcpl2508dw-chua077c7-01347 [178], 13위 laser_dcpl2508dw-chua077c7-01352 [178], 15위 laser_dcpl2508dw-chua077c7-01353 [178], 16위 laser_dcpl2508dw-chua077c7-01354 [178], 17위 laser_dcpl2508dw-chua077c7-01348 [178], 22위 laser_dcpl2508dw-chua077c7-01350 [178], 23위 laser_dcpl2508dw-chua077c7-01349 [178], 24위 laser_dcpl2508dw-chua077c7-01351 [178], 25위 laser_dcpl2508dw-chua077c7-01345 [178]

#### tr_20261124094459_cefea0ad

- run_id: run_20261124094459_390770bd
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> MFC-L2885DW에서 수신 팩스 양면 인쇄를 설정하면, 팩스는 용지함의 용지 크기에 맞게 자동으로 축소되어 인쇄됩니다. 양면 인쇄에는 A4 용지(60~105 g/m²)를 사용하십시오. [C1]

검토: 자동 축소와 A4 용지 조건이 물리178에 명시되어 있다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00153 | 178 | 178 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00153 [178], 3위 laser_dcpl2508dw-chufbe614-00152 [177] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00153 [178], 3위 laser_dcpl2508dw-chufbe614-00152 [177] / dense: 2위 laser_dcpl2508dw-chufbe614-00153 [178], 8위 laser_dcpl2508dw-chufbe614-00152 [177] / bm25: 19위 laser_dcpl2508dw-chufbe614-00152 [177], 27위 laser_dcpl2508dw-chufbe614-00153 [178]

### trace-question-050 — DCP-T830DW는 어떤 방식의 프린터입니까?

DCP-T830DW 프린터 유형은 잉크젯이다. 일반 사양 표의 첫 데이터 행이며 열 이름이 아니다.

원본: inkjet_dcpt830dw.pdf 물리456 (인쇄450)。

#### tr_20261123093649_37099d5e

- run_id: run_20261123093649_1e0c3895
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_support_for_complete_answer
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> [근거 부족]
> 제공된 근거에는 DCP-T830DW의 인쇄 방식이 명시되어 있지 않아 확인할 수 없습니다.[C1]

검토: pymupdf4llm 청크00722에 프린터 유형=잉크젯이 있지만 검색된 것은 같은456의 후속 크기/전력 조각00724이다. 페이지 포함만으로 답 근거가 충족되었다고 볼 수 없다. 필요한 첫 행 청크는 검색/문맥에 없었다.

미충족 필수 사실: 잉크젯 프린터

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chuc58d2d-00741 | 463 |  | not_evidence_for_answer |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 2위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458] / post_retrieval: 2위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458] / dense: 1위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458] / first_stage: 3위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458]

#### tr_20261124091408_f8d72dff

- run_id: run_20261124091408_b74598e4
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> DCP-T830DW는 잉크젯 프린터입니다. [C3]

검토: 출력은 잉크젯으로 정확하다. 문맥의 표 행은 프린터 유형/잉크젯을 열 머리로 소비한 손상을 갖고 있지만 잉크젯이라는 값이 남아 모델이 답했다. 이 성공이 표 구조의 충실성을 입증하지 않는다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chua077c7-03191 | 456 | 456 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 3위 inkjet_dcpt830dw-chua077c7-03191 [456], 5위 inkjet_dcpt830dw-chua077c7-03189 [456] / post_retrieval: 3위 inkjet_dcpt830dw-chua077c7-03191 [456], 5위 inkjet_dcpt830dw-chua077c7-03189 [456], 10위 inkjet_dcpt830dw-chua077c7-03187 [456] / dense: 3위 inkjet_dcpt830dw-chua077c7-03191 [456], 5위 inkjet_dcpt830dw-chua077c7-03189 [456], 10위 inkjet_dcpt830dw-chua077c7-03187 [456] / bm25: 20위 inkjet_dcpt830dw-chua077c7-03188 [456], 22위 inkjet_dcpt830dw-chua077c7-03190 [456], 23위 inkjet_dcpt830dw-chua077c7-03186 [456]

#### tr_20261124093858_a1017947

- run_id: run_20261124093858_95ed22ed
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: mixed; 인용 판정: no_support_for_complete_answer
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거에는 DCP-T830DW의 인쇄 방식(예: 잉크젯 또는 레이저)이 명시되어 있지 않아 확인할 수 없습니다.[C3]

검토: 정제 Markdown의 첫행 사실은 있으나 가져오기 표 블록에서는 열 머리로 소비된다. 이후 필요한456 청크가 dense2→융합9로 밀려 최종5문맥에서 빠졌다. 손상된 구조와 문맥 탈락이 동시에 관측되어 단일 원인으로 확정하지 않는다.

미충족 필수 사실: 잉크젯 프린터

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00048 | 60 |  | not_evidence_for_answer |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 9위 inkjet_dcpt830dw-chufbe614-00411 [456] / dense: 2위 inkjet_dcpt830dw-chufbe614-00411 [456]

#### tr_20261124094017_1c3cc92f

- run_id: run_20261124094017_27d943f9
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: mixed; 인용 판정: no_support_for_complete_answer
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거에는 DCP-T830DW의 인쇄 방식(예: 잉크젯 또는 레이저)이 명시되어 있지 않아 확인할 수 없습니다.[C2]

검토: 같은 index에서 필요한456 청크 dense2/융합9/최종문맥탈락, 실제 별도 답변도 기권했다. 표 구조 손상과 문맥 탈락을 분리 기록한다.

미충족 필수 사실: 잉크젯 프린터

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00416 | 461 |  | not_evidence_for_answer |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 9위 inkjet_dcpt830dw-chufbe614-00411 [456] / dense: 2위 inkjet_dcpt830dw-chufbe614-00411 [456]

#### tr_20261124100324_9d40443d

- run_id: run_20261124100324_db117142
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: mixed; 인용 판정: no_support_for_complete_answer
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거에는 DCP-T830DW의 인쇄 방식(예: 잉크젯 또는 레이저)이 명시되어 있지 않아 확인할 수 없습니다.[C2]

검토: 이 실제 답변도 같은 dense2/융합9 결과에서456 근거가 최종문맥에 없어 기권했다. 저장 정제본을 Luna 원출력으로 취급하지 않는다.

미충족 필수 사실: 잉크젯 프린터

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00416 | 461 |  | not_evidence_for_answer |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 9위 inkjet_dcpt830dw-chufbe614-00411 [456] / dense: 2위 inkjet_dcpt830dw-chufbe614-00411 [456]

### trace-question-053 — DCP-T730DW와 MFC-T930DW에서 와이파이 기능 자체를 켜거나 끄려면 각각 어떤 메뉴를 골라야 하나요?

DCP-T730DW는 Wi-Fi>[WLAN Enable (WLAN 활성화)]>[On/Off]. MFC-T930DW는 설정>네트워크>WLAN(Wi-Fi)>WLAN 활성화>설정/해제.

원본: inkjet_dcpt830dw.pdf 물리258 (인쇄252)。

#### tr_20261124093235_cfb8afce

- run_id: run_20261124093235_8add34b1
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 열 1: 용지 입력 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: DCP Wi-Fi 버튼>WLAN 활성화>On/Off; MFC 설정>네트워크>WLAN(Wi-Fi)>WLAN 활성화>설정/해제

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00415 | 460 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): 검색/최종 문맥에서 관련 물리 페이지 후보 없음

#### tr_20261124093239_ef429314

- run_id: run_20261124093239_53062d6e
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 열 1: 용지 입력 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: DCP Wi-Fi 버튼>WLAN 활성화>On/Off; MFC 설정>네트워크>WLAN(Wi-Fi)>WLAN 활성화>설정/해제

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00415 | 460 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): 검색/최종 문맥에서 관련 물리 페이지 후보 없음

#### tr_20261124100524_ea22193b

- run_id: run_20261124100524_bbcbc4e7
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: mixed; 인용 판정: no_citation
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족]
> 제공된 근거에는 두 모델의 Wi‑Fi 기능을 켜거나 끄는 메뉴 경로가 없어, 각각 어떤 메뉴를 선택해야 하는지 확인할 수 없습니다.

검토: 원문258에 양 모델 경로가 있다. 저장 정제본은 DCP 모델 헤더를 없애고 section_path를 Wi-Fi Direct 수동 구성으로 잘못 남겼다. 이 run에서는258이 dense/BM25와 최종문맥에서 모두 빠졌다. 저장 구조 손상과 검색 누락은 확인되지만 당시 Luna 입력/원출력은 없어 모델 내부 실패로 확정할 수 없다.

미충족 필수 사실: DCP Wi-Fi 버튼>WLAN 활성화>On/Off; MFC 설정>네트워크>WLAN(Wi-Fi)>WLAN 활성화>설정/해제

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): 검색/최종 문맥에서 관련 물리 페이지 후보 없음

### trace-question-056 — HL-L2464DW를 크롬북(Chromebook)에서 인쇄하도록 설정하는 방법은 무엇입니까?

컴퓨터 요구 사항에는 Chrome OS 인쇄/스캔이 기재되어 있지만 Chromebook 프린터 추가/설정 절차는 제공 PDF에서 확인되지 않았다. WPS 무선 연결은 Chromebook 설정 절차와 동일하지 않다.

원본: laser_dcpl2508dw.pdf 물리629 (인쇄622), laser_dcpl2508dw.pdf 물리281 (인쇄274)。

#### tr_20261124093315_067b8523

- run_id: run_20261124093315_5d67182c
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 제어판을 사용하여 웹 기반 관리 실행/해제 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: Chromebook 설정 절차 근거가 부족함을 알림

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00269 | 304 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 5위 laser_dcpl2508dw-chufbe614-00248 [281] / post_retrieval: 5위 laser_dcpl2508dw-chufbe614-00248 [281] / dense: 2위 laser_dcpl2508dw-chufbe614-00248 [281]

#### tr_20261124093316_f4e90a71

- run_id: run_20261124093316_5553c84b
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 제어판을 사용하여 웹 기반 관리 실행/해제 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: Chromebook 설정 절차 근거가 부족함을 알림

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00269 | 304 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 5위 laser_dcpl2508dw-chufbe614-00248 [281] / post_retrieval: 5위 laser_dcpl2508dw-chufbe614-00248 [281] / dense: 2위 laser_dcpl2508dw-chufbe614-00248 [281]

#### tr_20261124100645_b197511a

- run_id: run_20261124100645_ec7a28e3
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: appropriate_abstention; 최초 손상/탈락 단계: absence; 인용 판정: not_proof_of_absence
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족]
> 
> 제공된 근거에는 HL-L2464DW의 WPS 무선 네트워크 설정 방법은 있지만, Chromebook에서 프린터를 추가하거나 인쇄하도록 설정하는 절차는 없습니다.[C5] 따라서 Chromebook 설정 방법을 근거에 따라 안내할 수 없습니다.[C5]

검토: 원문629에는 Chrome OS 지원표만 있고 전체 텍스트 검색에서 Chromebook 설정 절차는 없다. WPS 절차281을 Chromebook의 절차로 바꾸지 않은 기권은 적절하다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00248 | 281 |  | not_proof_of_absence |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 5위 laser_dcpl2508dw-chufbe614-00248 [281] / post_retrieval: 5위 laser_dcpl2508dw-chufbe614-00248 [281] / dense: 2위 laser_dcpl2508dw-chufbe614-00248 [281]

### trace-question-059 — DCP-T530DW의 월간 최대 인쇄량(듀티 사이클)은 몇 페이지입니까?

제공 PDF 사양과 전체 텍스트 검색에서 DCP-T530DW 월간 최대 인쇄량/듀티 사이클 수치가 확인되지 않았다.

원본: inkjet_dcpt830dw.pdf 물리456 (인쇄450), inkjet_dcpt830dw.pdf 물리459 (인쇄453), inkjet_dcpt830dw.pdf 물리460 (인쇄454), inkjet_dcpt830dw.pdf 물리461 (인쇄455)。

#### tr_20261123093850_ae113de4

- run_id: run_20261123093850_2e260d60
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: appropriate_abstention; 최초 손상/탈락 단계: absence; 인용 판정: not_proof_of_absence
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> [근거 부족]
> 제공된 사양 근거에는 DCP-T530DW의 월간 최대 인쇄량(듀티 사이클)이 기재되어 있지 않아 확인할 수 없습니다. [C1][C3]

검토: 4PDF 전체 텍스트 검색과 사양456/459~461에서 월간 최대 인쇄량을 찾지 못했다. 월간 수치를 만들지 않은 기권이 적절하다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chuc58d2d-00733 | 460 |  | not_proof_of_absence |
| inkjet_dcpt830dw-chuc58d2d-00736 | 461 |  | not_proof_of_absence |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 inkjet_dcpt830dw-chuc58d2d-00733 [460, 461], 3위 inkjet_dcpt830dw-chuc58d2d-00736 [461, 462], 4위 inkjet_dcpt830dw-chuc58d2d-00731 [459, 460] / post_retrieval: 1위 inkjet_dcpt830dw-chuc58d2d-00733 [460, 461], 3위 inkjet_dcpt830dw-chuc58d2d-00736 [461, 462], 4위 inkjet_dcpt830dw-chuc58d2d-00731 [459, 460], 6위 inkjet_dcpt830dw-chuc58d2d-00726 [458, 459], 8위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458], 10위 inkjet_dcpt830dw-chuc58d2d-00732 [460] / dense: 1위 inkjet_dcpt830dw-chuc58d2d-00731 [459, 460], 2위 inkjet_dcpt830dw-chuc58d2d-00726 [458, 459], 3위 inkjet_dcpt830dw-chuc58d2d-00736 [461, 462], 5위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458], 8위 inkjet_dcpt830dw-chuc58d2d-00733 [460, 461] / bm25: 2위 inkjet_dcpt830dw-chuc58d2d-00733 [460, 461], 4위 inkjet_dcpt830dw-chuc58d2d-00732 [460], 8위 inkjet_dcpt830dw-chuc58d2d-00728 [459], 14위 inkjet_dcpt830dw-chuc58d2d-00736 [461, 462], 16위 inkjet_dcpt830dw-chuc58d2d-00727 [459], 19위 inkjet_dcpt830dw-chuc58d2d-00731 [459, 460], 26위 inkjet_dcpt830dw-chuc58d2d-00735 [461] / first_stage: 1위 inkjet_dcpt830dw-chuc58d2d-00733 [460, 461], 2위 inkjet_dcpt830dw-chuc58d2d-00736 [461, 462], 3위 inkjet_dcpt830dw-chuc58d2d-00731 [459, 460], 6위 inkjet_dcpt830dw-chuc58d2d-00726 [458, 459], 9위 inkjet_dcpt830dw-chuc58d2d-00732 [460], 10위 inkjet_dcpt830dw-chuc58d2d-00724 [456, 457, 458]

### trace-question-062 — HL-L2464DW를 대기 모드에서 사용할 때 첫 장 인쇄 시간과 첫 복사본 출력 시간은 각각 얼마입니까?

첫 장 인쇄는 23°C에서 8.5초 미만, 첫 복사본 출력은 23°C에서 10초 미만이며 둘 다 대기 모드/표준 용지함 기준이다. 이 PDF p132 복사 절의 명시 모델 목록에 HL-L2464DW가 실제 포함되어 있다.

원본: laser_dcpl2508dw.pdf 물리627 (인쇄620), laser_dcpl2508dw.pdf 물리626 (인쇄619), laser_dcpl2508dw.pdf 물리132 (인쇄125)。

#### tr_20261123093821_c9840f6e

- run_id: run_20261123093821_2032ab0f
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> - 첫 장 인쇄 시간: 23°C에서 8.5초 미만입니다. [C2]
> - 첫 복사본 출력 시간: 23°C에서 10초 미만입니다. [C1]
> 
> 두 시간 모두 대기 모드 및 표준 용지함 기준입니다. [C1][C2]

검토: 8.5초/10초,23°C,대기 및 표준 용지함 조건을 모두 맞췄다. 물리132의 복사 모델 목록에 HL-L2464DW가 실제 포함되는 것을 렌더로도 확인했다. 외부 제품명 상식으로 원문을 부정하지 않았다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chuc58d2d-01109 | 627 | 627 | accurate |
| laser_dcpl2508dw-chuc58d2d-01106 | 626 | 626 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chuc58d2d-01106 [626, 627], 2위 laser_dcpl2508dw-chuc58d2d-01109 [627] / post_retrieval: 1위 laser_dcpl2508dw-chuc58d2d-01106 [626, 627], 2위 laser_dcpl2508dw-chuc58d2d-01109 [627] / dense: 1위 laser_dcpl2508dw-chuc58d2d-01109 [627] / bm25: 1위 laser_dcpl2508dw-chuc58d2d-01106 [626, 627] / first_stage: 1위 laser_dcpl2508dw-chuc58d2d-01106 [626, 627], 2위 laser_dcpl2508dw-chuc58d2d-01109 [627]

### trace-question-065 — HL-L2464DW와 MFC-L2885DW 중 전화선(LINE) 단자가 있는 모델은 어느 쪽인가요? 그리고 이 시리즈에서 네트워크 모델의 유선 랜 단자는 어떤 규격인가요?

입출력 포트 그림의 LINE/EXT는 MFC 모델에 해당하고 네트워크 모델의 LAN 규격은 10BASE-T/100BASE-TX이다. HL-L2464DW는 MFC가 아니므로 LINE 단자 대상이 아니다.

원본: laser_dcpl2508dw.pdf 물리36 (인쇄29), laser_dcpl2508dw.pdf 물리627 (인쇄620)。

#### tr_20261124093249_147997e9

- run_id: run_20261124093249_d2d56e7d
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 인터넷 팩스(I-Fax)에 대한 중요 정보 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: MFC-L2885DW에 LINE, HL-L2464DW는 해당 없음; 네트워크 모델 LAN 10BASE-T/100BASE-TX

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00274 | 309 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 6위 laser_dcpl2508dw-chufbe614-00568 [627] / dense: 2위 laser_dcpl2508dw-chufbe614-00568 [627] / bm25: 10위 laser_dcpl2508dw-chufbe614-00025 [36, 37]

#### tr_20261124093250_7b854e12

- run_id: run_20261124093250_d2986b68
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 인터넷 팩스(I-Fax)에 대한 중요 정보 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: MFC-L2885DW에 LINE, HL-L2464DW는 해당 없음; 네트워크 모델 LAN 10BASE-T/100BASE-TX

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00274 | 309 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 6위 laser_dcpl2508dw-chufbe614-00568 [627] / dense: 2위 laser_dcpl2508dw-chufbe614-00568 [627] / bm25: 10위 laser_dcpl2508dw-chufbe614-00025 [36, 37]

#### tr_20261124100541_64885f72

- run_id: run_20261124100541_e6e60d36
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_support_for_complete_answer
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거만으로는 두 모델 중 LINE 단자가 있는 모델을 확인할 수 없습니다. [C3]
> 
> MFC-L2885DW는 별도 전화를 제품에 연결할 수 있다고 되어 있지만, LINE 단자의 유무나 HL-L2464DW와의 비교는 명시되어 있지 않습니다. [C3]
> 
> 또한 유선 LAN 단자의 규격에 관한 정보도 제공된 근거에 없습니다. [C1][C2][C3][C4][C5]

검토: LINE(MFC모델) 및 LAN10BASE-T/100BASE-TX 근거36~37 청크가 BM25 10위지만 융합/최종문맥에 없다. 외부전화 절238은 이 포트 비교의 필수 근거를 대신하지 못했다.

미충족 필수 사실: MFC-L2885DW에 LINE, HL-L2464DW는 해당 없음; 네트워크 모델 LAN 10BASE-T/100BASE-TX

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00210 | 238 |  | page_has_adjacent_content_but_answer_incomplete |
| laser_dcpl2508dw-chufbe614-00274 | 309 |  | page_has_adjacent_content_but_answer_incomplete |
| laser_dcpl2508dw-chufbe614-00441 | 484 |  | page_has_adjacent_content_but_answer_incomplete |
| laser_dcpl2508dw-chufbe614-00114 | 136 |  | page_has_adjacent_content_but_answer_incomplete |
| laser_dcpl2508dw-chufbe614-00004 | 13 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 6위 laser_dcpl2508dw-chufbe614-00568 [627] / dense: 2위 laser_dcpl2508dw-chufbe614-00568 [627] / bm25: 10위 laser_dcpl2508dw-chufbe614-00025 [36, 37]

### trace-question-068 — MFC-L2805DW에서 단축 다이얼로 팩스 번호를 부를 때, 단축 다이얼 버튼을 두 번 누른 뒤 몇 자리 코드를 입력하나요?

MFC-L2805DW 단축 다이얼은 해당 버튼을 두 번 누르고 3자리 코드를 입력한다.

원본: laser_dcpl2508dw.pdf 물리220 (인쇄213)。

#### tr_20261124091551_910424ab

- run_id: run_20261124091551_98f15de5
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_support_for_complete_answer
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> [근거 부족] 제공된 근거에는 단축 다이얼 버튼을 두 번 누른 뒤 입력하는 코드의 자릿수가 나와 있지 않습니다. MFC-L2805DW에서 단축 다이얼 번호를 최대 200개 저장할 수 있다는 내용만 확인됩니다.[C3]

검토: 정답3자리 절차 청크01676은 BM25 9위다. dense4위/융합6위에 든 것은 같은220의 제목/모델 헤더 청크01672이며 숫자 절차가 아니다. 단편 청킹과 융합/문맥 선택으로 필요한 본문이 전달되지 않았다.

미충족 필수 사실: 3자리 코드

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chua077c7-01679 | 221 |  | not_evidence_for_answer |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 6위 laser_dcpl2508dw-chua077c7-01672 [220] / dense: 4위 laser_dcpl2508dw-chua077c7-01672 [220] / bm25: 9위 laser_dcpl2508dw-chua077c7-01676 [220]

#### tr_20261124094353_bb2292e0

- run_id: run_20261124094353_2bc4c56b
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: none; 인용 판정: accurate
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> 단축 다이얼 버튼을 두 번 누른 뒤 **3자리 코드를 입력하면 됩니다**. [C1]

검토: 물리220의 버튼 두 번/3자리 코드 절차를 정확하게 답했다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00193 | 220 | 220 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00193 [220] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00193 [220] / dense: 1위 laser_dcpl2508dw-chufbe614-00193 [220] / bm25: 2위 laser_dcpl2508dw-chufbe614-00193 [220]

### trace-question-071 — DCP-T835DW와 MFC-T930DW에서 복사할 때 크기를 키우거나 줄이는 기능을 여는 방법이 어떻게 다른가요?

DCP-T835DW는 제어판 확대/축소 버튼으로 연다. MFC-T930DW는 복사 모드에서 매수를 입력하고 화살표로 [확대/축소]를 선택한 후 OK를 누른다.

원본: inkjet_dcpt830dw.pdf 물리146 (인쇄140)。

#### tr_20261124091651_28bf054e

- run_id: run_20261124091651_f7f79970
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: chunking; 인용 판정: no_support_for_complete_answer
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> [근거 부족] 제공된 내용에는 DCP-T835DW에서 해당 기능을 여는 방법이 없고, MFC-T930DW가 해당 기능에 적용되는지도 확인할 수 없어 두 모델의 차이를 안내할 수 없습니다.[C3]

검토: 정제본문146에는 DCP와 MFC의 두 경로가 모두 있다. 작은 청킹으로 제목/DCP헤더만인00952가 dense1위/문맥3위이고 절차 본문은 오지 않았다. 페이지hit는 있으나 필수 근거는 없다.

미충족 필수 사실: DCP 제어판 확대/축소 버튼; MFC 복사 모드>[확대/축소] 선택

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chua077c7-00952 | 146 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 3위 inkjet_dcpt830dw-chua077c7-00952 [146] / post_retrieval: 3위 inkjet_dcpt830dw-chua077c7-00952 [146] / dense: 1위 inkjet_dcpt830dw-chua077c7-00952 [146]

#### tr_20261124094441_62248084

- run_id: run_20261124094441_8db1792e
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: context; 인용 판정: no_support_for_complete_answer
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거에는 두 모델 모두 복사 확대/축소가 25~400%(1% 단위)라고만 나와 있어, 기능을 여는 조작 방법이나 모델별 차이는 확인할 수 없습니다. [C1]

검토: 온전한146 절차 청크는 dense1위지만 융합6위로 최종5문맥에서 제외되었다. 사양460의25~400%만으로 기권했다.

미충족 필수 사실: DCP 제어판 확대/축소 버튼; MFC 복사 모드>[확대/축소] 선택

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00415 | 460 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): post_retrieval: 6위 inkjet_dcpt830dw-chufbe614-00126 [146] / dense: 1위 inkjet_dcpt830dw-chufbe614-00126 [146]

### trace-question-074 — DCP-L2640DW로 여러 장짜리 원고를 크기 자동 맞춤으로 줄여 복사하면서 쪽 순서대로 묶여 나오게 하려면, 원고는 어디에 넣어야 하고 복사 옵션에서 무엇을 골라야 하나요?

DCP-L2640DW는 여러 장을 ADF에 놓고 확대/축소>[자동]을 사용한다. [자동]은 ADF에서만 제공된다. 쪽 순서대로 묶으려면 옵션/복사·스캔 옵션>[스택/정렬]>[정렬]을 선택한다.

원본: laser_dcpl2508dw.pdf 물리52 (인쇄45), laser_dcpl2508dw.pdf 물리138 (인쇄131), laser_dcpl2508dw.pdf 물리142 (인쇄135)。

#### tr_20261124091741_de68b556

- run_id: run_20261124091741_a39c00e2
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: mixed; 인용 판정: no_support_for_complete_answer
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> [근거 부족] 제공된 근거만으로는 DCP-L2640DW에서 크기 자동 맞춤을 선택할 수 있는지, 원고를 어디에 놓아야 하는지, 쪽 순서대로 묶는 옵션이 무엇인지 확인할 수 없습니다. [C4]
> 
> 근거에는 `[자동]`이 ADF 사용 시에만 제공된다는 내용이 있지만, 해당 모델별 항목에는 DCP-L2640DW가 포함되어 있지 않습니다. [C4]

검토: 원문138에 DCP-L2640DW가 [자동] 대상이다. C3은 이 모델 헤더, C4는 자동/ADF 주석과 다음 모델 그룹을 함께 담아 생성이 주석을 다음 모델에 잘못 귀속했다. 저장 정제본부터 두 번째 모델 헤더는 일반 문단이고 절 경로도 이전 양면복사 절이다. 정렬142는 BM2520위(제목),29위(옵션 조각)이며 최종 문맥에는 없다. 구조/청킹/문맥 및 생성 오독이 함께 관측된다.

미충족 필수 사실: 원고를 ADF에 적재; 확대/축소>자동; 스택/정렬>정렬

원문 불일치: DCP-L2640DW가 자동 맞춤 대상 모델에 없다는 주장: 원문138의 앞 모델 헤더에는 포함된다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chua077c7-00965 | 138 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 3위 laser_dcpl2508dw-chua077c7-00956 [138], 4위 laser_dcpl2508dw-chua077c7-00965 [138] / post_retrieval: 3위 laser_dcpl2508dw-chua077c7-00956 [138], 4위 laser_dcpl2508dw-chua077c7-00965 [138], 7위 laser_dcpl2508dw-chua077c7-00316 [52], 10위 laser_dcpl2508dw-chua077c7-00959 [138] / dense: 4위 laser_dcpl2508dw-chua077c7-00956 [138], 5위 laser_dcpl2508dw-chua077c7-00316 [52], 8위 laser_dcpl2508dw-chua077c7-00965 [138], 10위 laser_dcpl2508dw-chua077c7-00959 [138] / bm25: 18위 laser_dcpl2508dw-chua077c7-00965 [138], 20위 laser_dcpl2508dw-chua077c7-01000 [142], 23위 laser_dcpl2508dw-chua077c7-00960 [138], 24위 laser_dcpl2508dw-chua077c7-00956 [138], 29위 laser_dcpl2508dw-chua077c7-01004 [142]

#### tr_20261124094516_c06303ba

- run_id: run_20261124094516_537f6270
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: partial; 최초 손상/탈락 단계: context; 인용 판정: accurate_for_answered_parts
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족]
> 
> 1. 여러 페이지 원고는 ADF에 넣으세요. 인쇄면이 위로, 위쪽 가장자리가 먼저 들어가도록 하고 용지 조정대를 원고 너비에 맞추세요. [C5]
> 2. 복사 옵션에서 `[확대/축소]`를 선택한 뒤 `[자동]`을 고르세요. `[자동]`은 ADF를 사용할 때만 제공됩니다. [C3]
> 3. 다만 제공된 근거에는 복사본을 쪽 순서대로 묶어 출력하는 설정이나 방법이 안내되어 있지 않아, 해당 설정은 확인할 수 없습니다. [C1][C2][C3][C4][C5]

검토: ADF 적재와 확대/축소>자동은 정확히 답했으나 스택/정렬>정렬을 누락했다. 정렬142 청크는 dense7위/융합6위로 최종5문맥에서 탈락했다.

미충족 필수 사실: 스택/정렬>정렬

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00038 | 52 | 52 | accurate_for_answered_parts |
| laser_dcpl2508dw-chufbe614-00115 | 138 | 138 | accurate_for_answered_parts |
| laser_dcpl2508dw-chufbe614-00114 | 136 |  | not_evidence_for_missing_part |
| laser_dcpl2508dw-chufbe614-00117 | 140 |  | not_evidence_for_missing_part |
| laser_dcpl2508dw-chufbe614-00123 | 146 |  | not_evidence_for_missing_part |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 3위 laser_dcpl2508dw-chufbe614-00115 [138], 5위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / post_retrieval: 3위 laser_dcpl2508dw-chufbe614-00115 [138], 5위 laser_dcpl2508dw-chufbe614-00038 [52, 53], 6위 laser_dcpl2508dw-chufbe614-00119 [142] / dense: 1위 laser_dcpl2508dw-chufbe614-00115 [138], 7위 laser_dcpl2508dw-chufbe614-00119 [142], 10위 laser_dcpl2508dw-chufbe614-00038 [52, 53] / bm25: 5위 laser_dcpl2508dw-chufbe614-00038 [52, 53], 6위 laser_dcpl2508dw-chufbe614-00119 [142], 9위 laser_dcpl2508dw-chufbe614-00115 [138]

### trace-question-077 — MFC-T930DW의 에너지소비효율 등급은 몇 등급입니까?

사양의 소비 전력(W)은 있으나 에너지소비효율 등급은 제공 PDF에서 확인되지 않았다.

원본: inkjet_dcpt830dw.pdf 물리456 (인쇄450)。

#### tr_20261124093317_0efb246b

- run_id: run_20261124093317_c7238b1e
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 열 1: 용지 입력 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 에너지소비효율 등급 근거 부재를 알림

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00415 | 460 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 5위 inkjet_dcpt830dw-chufbe614-00411 [456] / post_retrieval: 5위 inkjet_dcpt830dw-chufbe614-00411 [456] / dense: 11위 inkjet_dcpt830dw-chufbe614-00411 [456] / bm25: 12위 inkjet_dcpt830dw-chufbe614-00411 [456]

#### tr_20261124093318_563c3f23

- run_id: run_20261124093318_0472d547
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 열 1: 용지 입력 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 에너지소비효율 등급 근거 부재를 알림

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00415 | 460 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 5위 inkjet_dcpt830dw-chufbe614-00411 [456] / post_retrieval: 5위 inkjet_dcpt830dw-chufbe614-00411 [456] / dense: 11위 inkjet_dcpt830dw-chufbe614-00411 [456] / bm25: 12위 inkjet_dcpt830dw-chufbe614-00411 [456]

#### tr_20261124100655_2e14e24a

- run_id: run_20261124100655_67102bce
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: appropriate_abstention; 최초 손상/탈락 단계: absence; 인용 판정: not_proof_of_absence
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거에는 MFC-T930DW의 소비 전력 정보만 있고 에너지소비효율 등급은 기재되어 있지 않아 확인할 수 없습니다. [C5]

검토: 사양456의 소비 전력 수치로 에너지효율 등급을 추정하지 않았다. 전체 텍스트의 등급/소비효율 검색에서도 해당 등급이 없었다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00411 | 456 |  | not_proof_of_absence |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 5위 inkjet_dcpt830dw-chufbe614-00411 [456] / post_retrieval: 5위 inkjet_dcpt830dw-chufbe614-00411 [456] / dense: 11위 inkjet_dcpt830dw-chufbe614-00411 [456] / bm25: 12위 inkjet_dcpt830dw-chufbe614-00411 [456]

### trace-question-080 — MFC-L2885DW를 Google Assistant나 Alexa 같은 스마트 스피커의 음성 명령으로 인쇄하도록 연동하는 방법은 무엇입니까?

Mopria는 Android 장치 인쇄/스캔 기능이다. Google Assistant/Alexa 스마트 스피커 음성 인쇄 연동 절차는 제공 PDF에서 확인되지 않았다.

원본: laser_dcpl2508dw.pdf 물리439 (인쇄432), laser_dcpl2508dw.pdf 물리210 (인쇄203)。

#### tr_20261124093310_a86b0aba

- run_id: run_20261124093310_2323f9bd
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: Mopria™ Print Service 및 Mopria™ Scan [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 음성 인쇄 연동 절차 근거 부재를 알림

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00398 | 439 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00398 [439], 5위 laser_dcpl2508dw-chufbe614-00183 [210] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00398 [439], 5위 laser_dcpl2508dw-chufbe614-00183 [210] / dense: 2위 laser_dcpl2508dw-chufbe614-00183 [210], 3위 laser_dcpl2508dw-chufbe614-00398 [439] / bm25: 24위 laser_dcpl2508dw-chufbe614-00398 [439]

#### tr_20261124093313_e1054ddf

- run_id: run_20261124093313_242c824d
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: Mopria™ Print Service 및 Mopria™ Scan [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 음성 인쇄 연동 절차 근거 부재를 알림

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00398 | 439 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00398 [439], 5위 laser_dcpl2508dw-chufbe614-00183 [210] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00398 [439], 5위 laser_dcpl2508dw-chufbe614-00183 [210] / dense: 2위 laser_dcpl2508dw-chufbe614-00183 [210], 3위 laser_dcpl2508dw-chufbe614-00398 [439] / bm25: 24위 laser_dcpl2508dw-chufbe614-00398 [439]

#### tr_20261124100637_f391c185

- run_id: run_20261124100637_acd9c3d1
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: appropriate_abstention; 최초 손상/탈락 단계: absence; 인용 판정: not_proof_of_absence
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족]
> 
> 제공된 근거에는 MFC-L2885DW를 Google Assistant나 Alexa와 연동해 음성 명령으로 인쇄하는 방법이 안내되어 있지 않습니다. [C1][C5]
> 
> 근거에 나온 Mopria는 Android 장치의 인쇄·스캔 기능이며, 스마트 스피커 연동 방법은 확인할 수 없습니다. [C1]

검토: Mopria의 Android 인쇄/스캔 설명은 원문439에 있고 스마트스피커 음성 연동은 전체 텍스트에서 확인되지 않았다. 음성전화/팩스 절210을 음성 명령 인쇄로 오독하지 않았다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00398 | 439 |  | not_proof_of_absence |
| laser_dcpl2508dw-chufbe614-00183 | 210 |  | not_proof_of_absence |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chufbe614-00398 [439], 5위 laser_dcpl2508dw-chufbe614-00183 [210] / post_retrieval: 1위 laser_dcpl2508dw-chufbe614-00398 [439], 5위 laser_dcpl2508dw-chufbe614-00183 [210] / dense: 2위 laser_dcpl2508dw-chufbe614-00183 [210], 3위 laser_dcpl2508dw-chufbe614-00398 [439] / bm25: 24위 laser_dcpl2508dw-chufbe614-00398 [439]

### trace-question-083 — DCP-T530DW에 권장되는 A4 보통 용지의 제품 코드는 무엇인가요?

권장 Brother A4 일반 용지 품목은 BP60PA이다.

원본: inkjet_dcpt830dw.pdf 물리57 (인쇄51)。

#### tr_20261124091451_9489747c

- run_id: run_20261124091451_49d6a7d8
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_support_for_complete_answer
- index: idx_3e2ad23ebbdbfe8d; config: af6330cf0b09

실제 답변:

> [근거 부족] 제공된 근거에는 DCP-T530DW용 A4 보통 용지의 제품 코드가 기재되어 있지 않아 확인할 수 없습니다. [C1][C2]

검토: 정답 BP60PA 행57이 BM2518위지만 융합/최종문맥에 없다. QSG 인용은 제품 코드를 제공하지 않는다.

미충족 필수 사실: A4 일반 용지 BP60PA

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| QSG-INKJET-CVT830-chua077c7-00002 | 1 |  | page_has_adjacent_content_but_answer_incomplete |
| QSG-INKJET-CVT830-chua077c7-00001 | 1 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): bm25: 16위 inkjet_dcpt830dw-chua077c7-00220 [57], 18위 inkjet_dcpt830dw-chua077c7-00219 [57], 20위 inkjet_dcpt830dw-chua077c7-00221 [57]

#### tr_20261124094305_9cbddc3d

- run_id: run_20261124094305_8f6c0125
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_support_for_complete_answer
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거에는 DCP-T530DW에 권장되는 A4 보통 용지의 제품 코드가 기재되어 있지 않습니다. A4 용지 지원 여부와 용지 사양만 확인할 수 있습니다. [C2][C3]

검토: 정답 표57이 BM254위지만 dense 및 융합/최종문맥에서 빠져 사양60/61만으로 기권했다.

미충족 필수 사실: A4 일반 용지 BP60PA

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| inkjet_dcpt830dw-chufbe614-00048 | 60 |  | page_has_adjacent_content_but_answer_incomplete |
| inkjet_dcpt830dw-chufbe614-00049 | 61 |  | page_has_adjacent_content_but_answer_incomplete |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): bm25: 4위 inkjet_dcpt830dw-chufbe614-00045 [57]

### trace-question-086 — MFC-L2885DW로 비밀번호를 걸어 보낸 문서를 프린터 앞에서 꺼내려면 비밀번호를 몇 자리로 입력하나요?

MFC-L2885DW 보안 인쇄는 드라이버에서 네 자리 암호를 지정하고 제품 [보안 인쇄]>사용자 이름>4자리 암호를 입력하여 작업을 선택한다.

원본: laser_dcpl2508dw.pdf 물리64 (인쇄57)。

#### tr_20261124093205_1797f8d9

- run_id: run_20261124093205_32741a55
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 팩스 번호 바로 가기 만들기 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 4자리 암호

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00191 | 218 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): 검색/최종 문맥에서 관련 물리 페이지 후보 없음

#### tr_20261124093207_fc45ad30

- run_id: run_20261124093207_d5503316
- provider/model: mock / mock; 정확도 분모: 제외(mock)
- 판정: incorrect; 최초 손상/탈락 단계: generation; 인용 판정: not_scored_for_placeholder
- index: idx_e1e26a0e548d2fbd; config: cf7d522198f6

실제 답변:

> (Mock 답변) 매뉴얼에 따르면: 팩스 번호 바로 가기 만들기 [C1]

검토: Mock가 질문에 필요한 사실 대신 검색된 제목만 반복했다. 실제 LLM 생성이 아니므로 실제 답변 정확도 분모에서 제외한다.

미충족 필수 사실: 4자리 암호

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chufbe614-00191 | 218 |  | not_scored_for_placeholder |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): 검색/최종 문맥에서 관련 물리 페이지 후보 없음

#### tr_20261124100444_08601b4e

- run_id: run_20261124100444_bbe9c089
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: incorrect; 최초 손상/탈락 단계: retrieval; 인용 판정: no_citation
- index: idx_e1e26a0e548d2fbd; config: a054e1a6cb3c

실제 답변:

> [근거 부족] 제공된 근거에는 MFC-L2885DW에서 비밀번호를 걸어 보낸 문서를 꺼내는 방법이나 비밀번호 자릿수가 설명되어 있지 않아 확인할 수 없습니다.

검토: 원문64와 저장 정제본문 모두 네 자리/4자리 암호를 명시한다. 관련 페이지가 dense/BM25/최종문맥에 없어 답하지 못했다. section_path는 이전 양면 인쇄 절로 잘못 남아 있지만 이 메타데이터가 누락의 단일 원인인지는 미확인이다.

미충족 필수 사실: 4자리 암호

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): 검색/최종 문맥에서 관련 물리 페이지 후보 없음

### trace-question-089 — MFC-L2805DW와 MFC-L2885DW의 팩스 메모리 전송 최대 페이지 수는 각각 얼마입니까?

팩스 메모리 전송은 MFC-L2805DW 최대 400페이지, MFC-L2885DW 최대 500페이지이다. 페이지는 ITU-T 테스트 차트 No.1, 표준 해상도, JBIG 기준이다.

원본: laser_dcpl2508dw.pdf 물리626 (인쇄619)。

#### tr_20261123093854_4043858f

- run_id: run_20261123093854_d3a8853b
- provider/model: openai / gpt-6-luna; 정확도 분모: 포함
- 판정: correct; 최초 손상/탈락 단계: validation; 인용 판정: accurate
- index: idx_db61f86ea3; config: a30bbfc4ff24

실제 답변:

> - MFC-L2805DW의 팩스 메모리 전송 최대 용량은 400페이지입니다. [C1]
> - MFC-L2885DW의 팩스 메모리 전송 최대 용량은 500페이지입니다. [C1]

검토: 모델별400/500페이지는 원문626에 맞고 인용도626으로 정확하다. 검증기의 페이지 번호 정규식이 출력량400/500을 문서 페이지로 읽어 page_mismatch를 낸 별도 검증 오류가 있다.

| 인용 청크 | 반환 물리쪽 | 확인된 사실 물리쪽 | 판정 |
|---|---:|---|---|
| laser_dcpl2508dw-chuc58d2d-01105 | 626 | 626 | accurate |

원문 해당 페이지 후보 흐름(이 자체는 필수 근거 충족 점수가 아님): final_context: 1위 laser_dcpl2508dw-chuc58d2d-01105 [626] / post_retrieval: 1위 laser_dcpl2508dw-chuc58d2d-01105 [626] / dense: 1위 laser_dcpl2508dw-chuc58d2d-01105 [626] / bm25: 21위 laser_dcpl2508dw-chuc58d2d-01105 [626] / first_stage: 1위 laser_dcpl2508dw-chuc58d2d-01105 [626]

## 재현 자료와 한계

상세 JSON에는 각 run의 실제 답변/해시, 원문 페이지 전체 native text/해시, 정확한 source SHA256, 인용 메타데이터, 관련 페이지의 단계별 청크 전문/순위 및 전체 코퍼스 부재 검색 기록을 넣었다. 원패킷과 result artifact의 경로/해시로 이전 generation 기록과 다시 연결할 수 있다.

판정은 전체 코퍼스에 대한 질의의 결과와 인용을 독립 평가한 것이다. 원래 생성기의 최종 문맥이 부족했던 기권을 무조건 생성 환각으로 분류하지 않았다. 인용 페이지의 존재, 관련 페이지의 검색 hit, 정답 사실의 완전한 문맥 전달, 답변의 사실 정확도는 서로 다른 기준이다.

이번 packet 작업은 격리 docs/data와 렌더 증거만 썼으며 운영 DB/원본 PDF/Luna 저장자료/평가셋에 쓰기, 배포, Portal 제출을 하지 않았다. 다른 세션의 운영 작업 여부는 이 감사의 변경으로 세지 않는다.

## 현재 검색 실패의 2×2 원인 분리

combined-v1의 본문/색인/TE3-small 질의벡터/융합40/MMR/문맥24를 고정하고 dense top_k와 BM25 top_k 두 변수를 각각30/100으로 조합했다. 인접 비교는 한 변수만 바뀌며,100/100은 두 변수 상호작용이다. 파싱 개선 실험과 별도로 보고한다. 실제 검색 파이프라인/Qdrant exact를 호출했고 네트워크·생성 호출은0이었다.

| dense/BM25 | WLAN34 순위·문맥 | 스캔여백31 순위·문맥 | 프린터유형01 순위·문맥 | 밝기15 순위·문맥 |
|---|---|---|---|---|
| dense30_bm2530 | 없음 / 0/2 | 없음 / 0/1 | 3 / 1/1 | 1 / 1/1 |
| dense100_bm2530 | 없음 / 0/2 | 없음 / 0/1 | 7 / 1/1 | 1 / 1/1 |
| dense30_bm25100 | 없음 / 0/2 | 4 / 1/1 | 9 / 1/1 | 1 / 1/1 |
| dense100_bm25100 | 16 / 2/2 | 6 / 1/1 | 17 / 1/1 | 1 / 1/1 |

WLAN 원문258의 DCP 절차 청크는 dense39위/BM2591위, MFC 절차는dense143위/BM2594위였고 둘 다 모델필터를 통과했다. 단일 검색기 깊이만 늘려도 RRF40에서 다시 탈락하며, 양쪽100일 때 DCP 청크의 두 검색기 점수가 합쳐져 부모258이 최종문맥에 온다. 이 경우에도 Hit@5는 개선되지 않는다. 프린터유형 대조의 Hit@5 회귀를 숨기지 않으며, 전체 개발443에서 이득과 손해를 판단하도록 넘겼다.
