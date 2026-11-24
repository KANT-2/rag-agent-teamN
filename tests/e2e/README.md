# 브라우저 E2E

```bash
npm ci
npx playwright install chromium
npm run test:e2e
npm run test:e2e:google
```

Python 의존성이 설치된 `.venv`와 Node.js 24를 사용합니다. 기존 Chromium을 사용하려면 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`에 실행 파일을 지정합니다.

각 실행은 `.uitest/e2e-<timestamp>` 아래에 새 PDF·평가셋·SQLite·API·워커를 만듭니다. `.env`를 읽지 않으며 운영 DB에 접근하지 않습니다. 실제 ORM, 큐, PDF 처리, 임베딩·검색·생성 공급자 코드와 HTTP 요청 형식을 사용합니다. OpenAI HTTP 응답은 결정적인 fixture로 대체하고 공식 제출 문서의 식별 정보도 합성 PDF에 맞춰 대체합니다. Google 세션은 테스트 서버 전용 로그인 경로로 구성합니다. 이 경로와 대체 응답은 운영 앱에서 가져오지 않습니다.

11개 화면, 작업의 모든 단계, 데이터 버전 생성·재실행·기존 버전, 실험·기록·충돌·지연 저장, 제출 빌드·잠금·해제, MCP 고정·복사·승인 코드·해제, 목록·결과 페이지 이동, Trace·산출물·미리보기·다운로드, 오류 재시도와 모바일 화면을 검사합니다. 105문항과 긴 후처리 Trace로 조건부 버튼을 표시합니다.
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
