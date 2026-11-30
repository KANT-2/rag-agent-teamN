# 격리 감사 보존 점검

검사 시각: 2026-11-25T07:15:38.601914+00:00. 운영 DB는 읽기 전용 URI와 query_only 및 하나의 읽기 트랜잭션으로 조회했다.

## 초기 해시와 직접 비교

| 파일 | 상태 | 현재 SHA256 |
|---|---|---|
| `docs/production-rollout.md` | unchanged | `66b82676007bd5fb738142db05be993385a1f816fe574b89ff6109f9f69e04f1` |
| `data/eval/golden_500_20261125.jsonl` | unchanged | `1a239b4fbb32eec6320cc915f6315b2597ac0d33a3e3f674e578b5e5fdd24ef6` |
| `data/eval/golden_500_dev_20261125.jsonl` | unchanged | `912f9cce9c1211b0faa558524bf0f3ce08239cf30244c71e711e57ae8e6045f8` |
| `data/eval/golden_500_holdout_20261125.jsonl` | unchanged | `99a660bca564213eb9eda33fc19671259118ac51bcafdb6545326697a76df255` |
| `data/eval/audit_20261124.jsonl` | unchanged | `8186fec5822386b7a9eb3db7f9f41bdf5f1f900d8ebb1d6deebad3d558ae105d` |
| `data/eval/audit_controls_20261124.jsonl` | unchanged | `dfbb5c2dde5a04550114ab6d95a8ea94037d4a9f69d111d5e9719f6aec3dcb8b` |
| `artifacts/.recoveries/golden93-XZj3QjRj/reconstructed-input.json` | unchanged | `802ec563153c2b57bd1ec31f0323a2227d5dd787c0c694d500c9600054da5924` |
| `data/pdfs/QSG-INKJET-CVT830.pdf` | unchanged | `9c48b9b77861f38384c260dc3156bbc616ab35d113d21de8aad74b7b90891c10` |
| `data/pdfs/QSG-LASER-CVL2480.pdf` | unchanged | `46ae3f930e39901434c11ebaf7dd18d31102f2bff567b783cf2aa074eb1ee43b` |
| `data/pdfs/inkjet_dcpt830dw.pdf` | unchanged | `8887de50224f50958ce4652873feb1761904176854e3f70517e6710a9d401287` |
| `data/pdfs/laser_dcpl2508dw.pdf` | unchanged | `b53fe97856ebb4cf5c7c1a1f0c21893452bd70337363a4e16e4f5b64e0992280` |

원본 저장 정제 아카이브 4개와 당시 manual 입력 blob 5개의 해시 식별도 다시 확인했다. 저장 정제본은 Luna API 원출력이 아니다. 원래 요청/응답 부재 상태는 바뀌지 않았다.

## 운영 설정과 기존 제출의 비교 한계

기존 제출 4개, stage 설정 0개, index head 15개에 대해 현재 시점의 정렬된 행 해시를 JSON에 기록했다. 초기 테이블 해시가 없으므로 세션 전체에서 동일했다고 판정할 수는 없다. 제출 생성·활성화·종료·배포를 실행하지 않았다. 토큰·API 키·자격 증명 테이블은 점검 대상에 포함하지 않았다.

main HEAD는 초기 `959248a0c522d7c9c2ebe32777aff56abecdc05c`에서 현재 `9edddc1ceaeed68f00c9f49b11bff3b0f8a9a949`로 관측됐다. 별도 동시 작업의 변경과 이 격리 감사의 무배포를 구분한다. main의 전체 현재 변경 파일 목록은 JSON에 보존했고, 기존 dirty `docs/production-rollout.md`는 위의 초기 직접 해시로 별도 비교했다. `.claude`는 현재 존재와 해시 목록의 집계만 기록하며 초기 해시가 없어서 내용 보존 여부는 미확인이다.

격리 공통 코어 `28`개 파일의 바이트는 초기 HEAD와 전부 같다.

## 검증 테스트

신규 인용 locator, 기존 페이지 경계/해결, 외부 입력 버전 및 기존 correction 테스트를 함께 실행해 **101 passed, 0 failed, 0 error, 0 skipped**를 확인했다. 기계 판독 상세는 `docs/data/luna-causal-component-tests-2026-11-25.json`, JUnit은 `artifacts/trace-full-audit/citation-version-correction-tests.xml`이다. 이 수치는 검색·답변 정확도가 아니라 구성 요소와 변경 가드 검증이다.

보존 상세: `docs/data/luna-causal-preservation-2026-11-25.json` (SHA256 `79fd2bf5b8e4d0b3025f7fbc0122cb4be83fba8ec67fb55ff506bf570b7850dc`).
