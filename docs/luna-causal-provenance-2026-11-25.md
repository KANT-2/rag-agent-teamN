# Luna 파싱 입력·출력 계보 재검증

확인 시각(UTC): 2026-11-25T06:15:22.139235+00:00

## 확인 결론

**1,108쪽은 원본 PDF 및 저장 정제본의 페이지 수이고, 1,082쪽은 앱의 manual import 입력 페이지 수다. 당시 Luna 모델에 실제 전송한 페이지 수는 미확인이다.**

저장 정제본을 Luna 원출력으로 취급하지 않았다. 당시 요청 텍스트·이미지·프롬프트·페이지 범위·원응답은 현재 찾은 자료로 검증할 수 없다. RAG 답변 생성용 gpt-6-luna 트레이스는 파싱 요청 증거가 아니다.

| 원본 PDF | 원본/저장 정제 쪽수 | manual 입력 | 제외 물리 페이지 |
|---|---:|---:|---|
| QSG-INKJET-CVT830.pdf | 7 | 7 | 없음 |
| QSG-LASER-CVL2480.pdf | 2 | 2 | 없음 |
| inkjet_dcpt830dw.pdf | 466 | 462 | 25, 280, 283, 449 |
| laser_dcpl2508dw.pdf | 633 | 611 | 53, 115, 125, 134, 137, 162, 164, 193, 195, 226, 258, 265, 320, 419, 464, 509, 517, 539, 556, 577, 595, 616 |

제외 26쪽은 저장 행에서 navigation_only=true이며 정제 본문이 비어 있다. 원본 텍스트를 다시 확인한 결과 관련 정보/탐색 링크와 쪽 번호다. 24쪽은 관련 정보 제목이 있고, 잉크젯 25쪽과 레이저 320쪽은 앞 페이지 관련 링크의 계속이다. 각 원본 링크 대상과 텍스트, 렌더 해시는 동반 JSON에 기록했다. 이 결과는 원본 전체를 새로 시각 검수했다는 뜻이 아니다.

## 저장 계보 비교

- 공유 archive: `idx_33ef8cf44fa07548`.
- 과거 운영 입력: `idx_e1e26a0e548d2fbd`; import 입력 SHA-256 `2a7ee870e1013d824bddb36170ebc65db5a732319794feb1b06367c9914faf49`.
- 운영 parse: `step_20261124092156_2e291193`, trace `tr_20261124092155_4ef99991`.
- 네 버전의 manual 입력 객체 합집합과 과거 운영 입력: 동일.
- 저장 행→공유 archive→운영 parse의 text, raw_text, blocks, section_path, restoration: 불일치 0건.

JSON physical_page_map은 1,108개 물리 페이지마다 원본 파일·저장 버전·텍스트/블록/정제본 해시·절 경로·입력 포함 여부를 기록한다. 현재 PDF 텍스트 재추출 해시는 별도 필드이며 당시 Luna 입력 해시로 간주하지 않는다.

## 당시 모델 입출력의 확인 한계

| 자료 | 현재 확인 범위 |
|---|---|
| 원본 PDF | 네 파일 실제 바이트 해시 및 페이지 수 일치 |
| 저장 정제본 | lab_runs payload.rows.restoration, 공유 archive, import input blob |
| 당시 원본 외부 JSONL | 기존 import 메타데이터의 경로/해시만 남음; 해당 파일 현재 없음 |
| 실제 Luna 요청 텍스트·이미지·프롬프트·페이지 범위 | 미확인 |
| Luna 원응답/응답 ID/모델 호출 영수증 | 미확인 |
| 지금 재구성본 | 별도 파생 버전; 과거 모델 원출력이라고 부르지 않음 |

검색 범위는 저장소의 관련 추적 파일과 reachable Git 이력, artifacts/recovery 파일 목록, 운영 DB의 import jobs/lab_runs/input_blobs/parsed artifacts/pdf_parsing traces다. 이 범위에서 찾지 못했다는 결과이며, 다른 외부 시스템에 자료가 존재하지 않는다고 단정하지 않는다.

원본 JSONL→저장 restoration 동일성은 이전 감사가 기록한 결과다. 현재 그 원본 JSONL이 없으므로 이번 실행에서 새로 검증한 결과로 보고하지 않는다. 이번에 직접 재검증한 경계는 저장된 버전→공유 archive→운영 parse다.

## 원본 해시

- `QSG-INKJET-CVT830.pdf`: `9c48b9b77861f38384c260dc3156bbc616ab35d113d21de8aad74b7b90891c10`
- `QSG-LASER-CVL2480.pdf`: `46ae3f930e39901434c11ebaf7dd18d31102f2bff567b783cf2aa074eb1ee43b`
- `inkjet_dcpt830dw.pdf`: `8887de50224f50958ce4652873feb1761904176854e3f70517e6710a9d401287`
- `laser_dcpl2508dw.pdf`: `b53fe97856ebb4cf5c7c1a1f0c21893452bd70337363a4e16e4f5b64e0992280`

## 보존 조건

운영 DB는 읽기 전용 트랜잭션으로만 열었다. 원본 PDF, 저장 Luna 자료, 운영 설정, 평가셋, 기존 제출을 변경하지 않았으며, 모델 호출·배포·제출은 수행하지 않았다. 새 보고서와 재실행 스크립트·렌더만 격리 작업 트리에 생성했다.

## 렌더 확인과 현재 재구성본

제외 26쪽의 원본 PDF를 새로 렌더하고 상단 190 PDF point 영역을 네 장의 contact sheet로 직접 확인했다. 24쪽은 초록색 관련 정보 표제와 탐색 링크이고, 잉크젯 25쪽/레이저 320쪽은 앞 페이지 링크가 이어진 부분이다. 이는 문서 전체 1,108쪽의 시각 검수를 의미하지 않는다. 당시 Luna에 전달한 이미지와도 구별한다.

`artifacts/.recoveries/golden93-XZj3QjRj/recovery-status.json`은 `reconstructed_input_only_not_submission_ready`와 `original candidate-config.json`, `exact vector matrix / matching validation snapshot`, `complete page role and provenance enrichment` 부재를 기록한다. 그 기록에서 복구 전 입력 SHA-256은 `2a7ee870e1013d824bddb36170ebc65db5a732319794feb1b06367c9914faf49`, 파생 입력은 `802ec563153c2b57bd1ec31f0323a2227d5dd787c0c694d500c9600054da5924`다. 이 재구성본의 검증은 별도 버전·실험이며, 과거 후보와 동일하다고 주장하거나 과거 93%를 승계할 수 없다.
