# 브라우저 E2E

```bash
npm ci
npx playwright install chromium
npm run test:e2e
npm run test:e2e:full  # 전체 화면 감사가 필요할 때만
npm run test:e2e:google
```

Python 의존성이 설치된 `.venv`와 Node.js 24를 사용합니다. 기존 Chromium을 사용하려면 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`에 실행 파일을 지정합니다.

기본 실행은 결과 재사용 → 실험 이름 변경 → 작업 이름 변경 → 질문·답변 완료 → 답변 무한 스크롤의 실제 사용자 흐름만 검증합니다. 전체 화면·버튼 수집은 `test:e2e:full`로 따로 실행하며 배포마다 반복하지 않습니다. 워커 SIGKILL 복구는 `npm run test:recovery`로 격리 DB와 별도 프로세스에서 검증합니다.

각 실행은 `.uitest/e2e-<timestamp>` 아래에 새 PDF·평가셋·SQLite·API·워커를 만듭니다. `.env`를 읽지 않으며 운영 DB에 접근하지 않습니다. 실제 ORM, 큐, PDF 처리, 임베딩·검색·생성 공급자 코드와 HTTP 요청 형식을 사용합니다. OpenAI HTTP 응답은 결정적인 fixture로 대체하고 공식 제출 문서의 식별 정보도 합성 PDF에 맞춰 대체합니다. Google 세션은 테스트 서버 전용 로그인 경로로 구성합니다. 이 경로와 대체 응답은 운영 앱에서 가져오지 않습니다.

12개 화면, 작업의 모든 단계, 데이터 버전 생성·재실행·기존 버전, 실험·기록·충돌·지연 저장, 제출 빌드·잠금·해제, MCP 고정·복사·승인 코드·해제, 목록·결과 페이지 이동, Trace·산출물·미리보기·다운로드, 오류 재시도와 모바일 화면을 검사합니다. 105문항과 긴 후처리 Trace로 조건부 버튼을 표시합니다.
`--only 'work data sources:'`는 두 PDF의 저장된 파싱·청킹·임베딩 결과를 단계별 작업에서 선택하고 적용하는 흐름과 모바일 화면을 검사합니다.

결과 폴더에 시나리오 결과, 버튼 소스 위치별 클릭 기록, 예상하지 않은 HTTP 오류, 실패 화면, API·워커 로그, 다운로드 파일과 `report.md`를 남깁니다. 테스트 빌드만 버튼 소스 식별 속성을 추가하며 운영 번들은 변경하지 않습니다.

두 실행의 버튼 결과를 합치려면 다음을 사용합니다.

```bash
node tests/e2e/report.cjs .uitest/e2e-LOCAL .uitest/e2e-GOOGLE
```

실패 항목을 빠르게 재현할 때는 완료된 환경을 복제할 수 있습니다. 원래 실행 폴더는 보존됩니다.

```bash
E2E_REUSE="$PWD/.uitest/e2e-LOCAL" npm run test:e2e -- --only 'previews:'
```

실제 Google OAuth, 외부 MCP 클라이언트 연결, Portal 제출, 유료 API 응답 품질, 운영 Docker·Qdrant 연결은 별도 환경에서 확인해야 합니다. 로컬 결과를 해당 외부 연결의 성공으로 집계하지 않습니다.

홈 노선도와 캐시 관리만 검사하려면 다음 명령을 사용합니다.

```bash
npm run test:e2e -- --only 'home'
npm run test:e2e -- --only 'settings'
```

홈 시나리오는 합성 데이터로 직접 질문과 공식 제출 분리, 최근/이전 실패, 재실행, 실제 질문 API, 역의 키보드 이동, 모바일 너비와 다크 모드를 검사합니다. 1440px와 390px 스크린샷은 `.uitest/home-transit/home-1440.png`, `home-390.png`에 저장하며 Git에 포함하지 않습니다. 전 화면 메뉴는 `--only 'navigation:'`, 모바일 전 화면 배치는 `--only 'responsive:'`로 선택할 수 있습니다. 서버 소켓이나 Chromium 실행을 차단하는 환경에서는 브라우저 검증을 진행할 수 없습니다.

현재 샌드박스에서는 Chromium과 TestClient를 실행하지 않아요. 이 환경에서는 E2E를 작성하고 `node --check`로 문법만 확인해요. 사람이 브라우저가 허용된 환경에서 아래 시나리오를 실행해 주세요. 의존성 설치는 이 작업에서 하지 않아요.

```bash
npm run test:e2e -- --only 'layout: no shift on navigation'
npm run test:e2e -- --only 'beginner:'
```

레이아웃 시나리오는 새 탭에서 처음 방문하는 경로와 다시 방문하는 경로를 모두 검사해요. 각 메뉴 클릭 뒤 3초 동안 `layout-shift`를 합하고 `hadRecentInput`도 포함해요. 합이 0.001 미만인지와 상단 링크 x좌표가 같은지 확인해요. 느린 응답에서도 확인하도록 API 응답을 지연해요.

pytest는 TestClient 호출과 관련 fixture를 수집 단계에서 건너뛰는 선택형 플러그인으로 실행할 수 있어요. 일반 실행에는 영향을 주지 않아요. 운영 경로와 분리한 임시 경로를 먼저 지정해 주세요.

```bash
PYTHONPATH=tests:. RAG_SKIP_DOTENV=1 RAG_DATA_DIR=/tmp/beginner-pytest/data RAG_ARTIFACT_DIR=/tmp/beginner-pytest/artifacts RAG_DB_PATH=/tmp/beginner-pytest/artifacts/test.sqlite3 .venv/bin/python -m pytest -p sandbox_guard -q
```

옵션 예시·뜻 지도·답 중심 실행 기록 시나리오는 다음처럼 골라 실행해요. 이 작업의 샌드박스에서는 작성과 문법 검사만 했어요.

```bash
npm run test:e2e -- --only 'examples:'
npm run test:e2e -- --only 'embedding learning:'
npm run test:e2e -- --only 'traces:'
```

옵션 시나리오는 실제 PDF 표, 조각 경계, 후보 수의 버리는 선을 검사해요. 뜻 지도는 점의 키보드 선택과 단어 칩 탐색 동작을 검사해요. 연습용 hash 모델의 동의어 품질은 검사하지 않아요. 실행 기록은 첫 요약의 답·근거·판정, 역의 조각 카드, 질문 실행과 작업 큐로 나뉜 이동을 검사해요. 새 노선은 화면 안에서 줄바꿈하며, 각 줄을 왼쪽에서 오른쪽으로 읽어요.


## 수정 라운드 1 재검증

`b7b7e66` 기준 실패 26개의 이름·앱/테스트 판단·수정 근거는 [revision-1.json](revision-1.json)에 있어요. 서버 로그에서 발견한 조각 버전 예시의 `catalog_records` 인자 오류도 고쳤어요. `missing-e2e`를 넣어 실패·재시도를 검사하는 워커 오류는 의도한 시나리오예요.

전체 E2E를 새 환경에서 실행해 주세요. 기존 실행 폴더를 재사용하면 앞 단계에서 만들지 못한 설정·벡터 때문에 연쇄 실패가 남을 수 있어요. 레이아웃 검사는 입력 직후 이동도 합쳐 0.001 미만 기준을 유지하며, 실험 검색 칸의 위치와 큐 아래 불필요한 공백도 확인해요. 지도는 API 응답과 실제 점 개수가 모두 0보다 커야 해요. 공유 색인과 작업 결과 두 경로를 검사해요. 노선은 데스크톱·모바일에서 모든 역이 화면 폭 안에 있어야 해요.

실제 e5 이웃 품질은 복사한 검증용 DB와 산출물로 아래 명령을 실행해 확인해 주세요. 운영 DB는 열지 않아요. `토너`, `용지 걸림`, `무선 LAN`, `팩스`의 이웃과 상대 등급·코사인을 출력해요. 이 스크립트는 CI에서 실행하지 않아요.

```bash
PYTHONPATH=. .venv/bin/python scripts/inspect_embedding_words.py \
  --db /tmp/review/snapshot.sqlite3 --artifacts /tmp/review/artifacts \
  --index-version idx_example --owner learner
```

OpenAI 모델은 먼저 표시된 비용을 확인한 뒤에만 `--confirm-cost`로 다시 실행해요. 로컬 모델은 이미 저장된 모델 파일을 사용해요.


## 수정 라운드 2 재검증

데이터 하위 메뉴는 각 화면 본문에 있어요. 레이아웃 시나리오는 공용 상단 바와 `main-col`의 좌표·폭을 화면마다 비교하고, 찾아보기 표와 실행 기록 개수의 로딩 전후 위치도 확인해요. `layout-shift` 전체 합계 0.001 미만 기준은 같아요.

남은 시나리오는 근거 확인 전에 현재 설정으로 답을 다시 만들고, 마법사 실행 계획 영역이 늦게 채워져도 고급 설정을 밀지 않는지 확인해요. 용어 말풍선은 현재 PDF 화면의 버튼에서 Tab으로 용어에 이동해 검사해요. DOM이 남아 있는 숨겨진 작업 화면의 첫 용어를 선택하지 않아요.

단어 점검은 원본 PDF만으로도 실행할 수 있어요. 운영 DB를 열지 않아요.

```bash
PYTHONPATH=. .venv/bin/python scripts/inspect_embedding_words.py --pdf data/pdfs/*.pdf --audit-only
PYTHONPATH=. .venv/bin/python scripts/inspect_embedding_words.py --pdf data/pdfs/*.pdf
```

실제 실행 예시는 [inspect_embedding_words.sample.txt](../../scripts/inspect_embedding_words.sample.txt)에 있어요. 저장된 로컬 e5 모델과 원본 4개 PDF 1,108쪽으로 별도 계산했으며, 운영 색인 자체를 재현한 결과는 아니에요. 토너의 앞 네 이웃은 토너 교체(0.9558), 토너 없음(0.9500), 토너 카트리지(0.9484), 토너 부족(0.9442)이었어요. 그 뒤에는 서버·스캐너 등 관련성이 낮은 단어도 남아요. 모델 결과를 수작업으로 바꾸지 않아요.

원본에서 토너 255회, 토너 카트리지 152회, 드럼 238회가 확인됐어요. 이전 방식도 원문 전체에서는 이 단어를 상위 300개 안에 뽑았지만, 기존 e5 캐시 두 개에는 소모품 다섯 용어가 모두 없었어요. 앞 2,000개 조각·앞 4,000자만 읽던 입력 편향이 주요 원인으로 보여요. 드럼 유닛은 원문 1회로 빈도만 보면 11,159위였고, 새 도메인 우선 선정으로 포함됐어요.

사람은 복사한 색인 DB에서 기존 스냅샷 명령에 `--audit-only`를 붙여 해당 색인의 전체/이전 2,000개 범위 출현 수와 선택 여부를 확인해 주세요. 새 단어 선정 캐시는 버전 3이라 이전 목록을 재사용하지 않아요. OpenAI 색인은 새로운 단어 묶음을 변환하기 전 비용 확인이 다시 필요해요.


## UX 라운드 V1–V9

이 샌드박스에서는 E2E를 실행하지 않았어요. 기존 설치를 쓰는 검증 환경에서 전체 E2E와 아래 항목을 확인해 주세요.

- `jobs:`: 전용 작업 큐, 전체/내 작업·상태 필터, 실패 해결 경로, 상단 배지, 이전 작업 탭 주소 이동
- `ux:`: 최소 PDF 바로 시작·자동 이름, 정답 없는 답 요약, 빈 비교 추천→마법사, 모바일 메뉴, 버전 카드·날짜 칩·최신 뜻 지도
- `home:`: 데스크톱 안내와 노선도가 겹치지 않는지, 모바일 하단 시트가 질문 입력을 가리지 않는지
- `submission:`: 1→2→3→4 체크리스트, 새 토큰 복사 전 유지, 잠금 중 변경 이유, Portal 복사·평가 종료
- `layout: no shift on navigation`: 작업 큐를 포함한 모든 메뉴를 이동해요. 실험 있음/없음, 모든 layout-shift(입력 포함), 0.001 미만 기준과 공용 셸·상단 링크 위치 검사는 유지해요.

데이터 목록과 페이지는 1440/900/390px에서 확인해요. 기술 정보 표는 상자 안에서만 가로로 스크롤하며 페이지 자체는 넘치면 안 돼요. 작업 큐의 취소는 기존 취소 API가 있는 내 단계 작업만 지원해요. 남은 시간은 실제 진행률이 있을 때만 추정해요.


팀 공용 조회는 `--only 'team history:'`, Google 두 사용자 권한은 `--google --only 'two-owner'`로 확인합니다. 다른 작성자 닉네임으로 작업을 찾고, 결과·Trace를 열며, 편집·실행·취소 버튼 대신 **이 설정으로 내 작업 만들기**가 보이는지 확인합니다. 복사 후에는 본인 작업을 편집할 수 있어야 하고 원 작업의 revision은 유지되어야 합니다.
