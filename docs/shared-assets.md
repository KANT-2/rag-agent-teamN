# 공유 자산과 실험 재현

실험 데이터는 `experiment-data/` 아래에서 Git LFS로 관리한다. ID는 파일 내용의 SHA-256이다. 같은 파일을 여러 실험에서 쓰면 한 번만 저장한다.

| 디렉터리 | 내용 |
| --- | --- |
| `original/` | 원본 PDF. 문서명과 원본 ID의 연결은 replay에 기록한다. |
| `parse/` | 페이지별 파싱 결과와 의미 블록, 검색 엔진이 사용하는 문서 스트림. 수동 파싱 결과도 원래 구조를 보존한다. |
| `chuck/` | 청크 본문·계층·출처와 검색 표현. 경로 이름은 `chuck`이다. |
| `vector/` | 벡터 행렬과 청크 ID↔행 번호 매핑. |
| `settings/` | 전체 실행 설정, 단계별 설정, 프롬프트, 코드 변경분. |
| `question/` | 평가 질문셋. |
| `replay/` | `<SHA-256>.replay.json` 실행 참조와 고유한 실행 결과·단계 Trace. |

replay는 `original`, `parse`, `chuck`, `vector`, `settings`, `question`의 ID를 참조한다. `files`는 기존 실행 엔진의 논리 파일명과 공유 자산 사이의 연결이며, 파일을 복사해 넣지 않는다. 설정은 JSON 자산으로 보존하고 YAML은 기존 연산자를 호출할 때 서버 캐시에만 생성한다.

## 실행과 공유

`python -m lab run --config configs/baseline.yaml --dataset <개발셋> --title <설명> --parent <replay ID> --no-generate`로 실행한다. `RAG_LAB_URL`이 설정되어 있으면 서버에서 전체 실험을 실행한다. 서버 결과를 내려받은 다음 출력된 `lab push experiment-data/replay/<ID>.replay.json`을 실행한다. `lab push`는 해당 replay와 참조 자산만 커밋하고 push한 뒤 인증된 공유자를 서버에 남긴다. 일반 git push의 공유자는 추정하지 않는다.

공유된 replay를 다시 실행하려면 `python -m lab run --replay experiment-data/replay/<ID>.replay.json`을 사용한다. 서버는 저장된 청크와 벡터를 복원해 검색·리랭킹·근거 선택·생성·평가를 실행한다. 검색만 바꿀 때에는 파싱·청킹·문서 임베딩을 반복하지 않는다. 문서 임베딩이 필요한 새 실험과 검색 질문의 임베딩은 서버가 API 요청으로 처리한다.

`GET /api/replays`, `GET /api/replays/{id}/view`, `GET /api/replays/{id}/content`는 커밋된 데이터를 읽는다. `POST /api/replays/run`은 전체 파이프라인 실행 요청이며 `replay`를 지정하면 해당 벡터 자산을 사용한다. 입력 설정의 파싱·청킹·임베딩 조건이 기존 자산과 다르면 실행 전에 거절한다. `/api/records`는 이전 클라이언트 호환 경로다.

## 벡터 캐시와 제출

벡터 DB는 공유 자산의 실행 캐시다. 캐시 식별자는 파싱·청크·벡터·행 매핑·임베딩 설정에 의해 정해진다. 캐시에 없으면 저장된 벡터를 복원한다. LFS 파일을 읽을 수 없을 때 자동으로 다시 임베딩하지 않는다.

제출 활성화 시 벡터 캐시에 영속적인 제출 pin을 남긴다. 평가 종료로 pin을 해제하지 않는다. 보호된 캐시의 삭제는 벡터 저장소 계층에서 차단한다. 새로운 replay의 서버 재현은 실행 코드와 기록 코드의 일치를 확인하며, 맞지 않으면 해당 코드를 배포해야 한다.

## 이전 데이터 정리

이전 `records/rec_*` 추출본은 공유 자산과 replay로 옮긴 뒤 검증하고 제거한다. 이전 작업 브랜치는 새 브랜치 업로드·검증 뒤 제거하며, 다른 팀 브랜치는 유지한다. 실행 DB와 인증 정보, API 키, `.env`, 실행 캐시는 커밋하지 않는다.
