# 로컬 결과를 원격 실험실에 올리기

로컬 서버가 ZIP 묶음을 **원격 HTTP API로 push**한다. 원격 SQLite·Qdrant에 직접 연결하거나
디렉터리를 복사하지 않는다. 저장된 벡터를 재계산하지 않는다. 원본 PDF·DB 파일·인증 정보는 묶지 않는다.

## 사용하기

1. 원격 실험실에서 본인의 개인 API 키(`rlab_…`)를 발급한다.
2. 로컬 **설정 → 원격 실험실**에 원격 HTTPS 주소, 개인 키, 장비 이름을 저장한다.
   주소는 앱의 origin이다(예: `https://lab.example.com`, `/api` 제외). 루프백 개발 서버는 HTTP도 허용한다.
3. PDF·청킹·임베딩 버전의 **원격에 올리기**, 또는 실험 상세의 같은 버튼을 누른다.
4. 새로 만들 항목 수, 이미 있는 항목 수, PDF 누락과 경고를 확인하고 **확인하고 올리기**를 누른다.
   점검 당시의 묶음을 저장하므로 확인 후 로컬 결과가 달라져도 업로드 내용이 바뀌지 않는다.
5. 로컬 서버가 업로드하고 원격 Job 진행률을 대신 조회한다. 완료 후 원격 `/jobs?job=…` 링크를 연다.
   원격 작업 상세의 매핑에서 무엇이 들어왔는지 확인할 수 있다.

원격에 같은 SHA-256의 PDF가 없으면 업로드를 받지 않는다.
`원격에 laser_dcpl2508dw.pdf(같은 내용)가 없어요.`처럼 표시한다.
파일명이 달라도 내용이 같으면 허용하며 결과의 PDF 참조를 원격 파일명으로 바꾼다.
PDF를 원격에 준비하는 작업은 이 기능에 포함하지 않는다.

CLI:

```bash
export RAG_REMOTE_API_KEY='rlab_…'
.venv/bin/python scripts/push_remote.py --remote https://lab.example.com \
  --device '민수의 노트북' --item embedding:idx_123 --item experiment:exp_456 --dry-run
# 점검 후 같은 명령에서 --dry-run을 빼면 업로드한다.
```

`--item`은 반복 가능하다. `embedding:<id>`는 저장한 임베딩 버전 또는 색인 ID를 찾는다.
`parsing:<id>`, `chunking:<id>`, `index:<id>`, `experiment:<id>`, `run:<id>`, `work:<id>`,
`output:<id>`, `search:<id>`도 지원한다. 로컬 결과 소유자가 `local`이 아니면 `--owner`로 지정한다.
**원격 owner는 항상 키 주인**이며 `--owner`나 manifest의 닉네임으로 바꿀 수 없다.
CLI는 점검·접수 결과(`import_id`, `job_id`)를 출력한다. 이후 진행은 원격 `/jobs`에서 확인한다.

## 설정과 기존 DB

| 환경변수 | 기본값 | 역할 |
| --- | --- | --- |
| `RAG_IMPORTS_ENABLED` | `1` (켜짐) | 수신 `/api/imports*` 전체 활성화. `0`이면 404 |
| `RAG_IMPORT_MAX_MB` | `256` | 수신 ZIP 크기와 **압축 해제 전체 크기** 각각의 MiB 상한 |
| `RAG_REMOTE_API_KEY` | 없음 | CLI 전송용 원격 개인 키. 서버의 OpenAI 키와 별개 |
| `RAG_REMOTE_DEVICE` | `내 컴퓨터` | CLI 장비 이름 기본값 |

기본 켜짐을 택했다. 수신 API는 로컬 모드·Google 로그인 여부와 관계없이 유효한 개인 Bearer 키를
반드시 요구한다. 기존 키의 다른 API에 대한 조회 전용 정책은 유지한다.

기존 `app/storage/db.py`의 잠금 + `Base.metadata.create_all` 방식을 그대로 사용한다.
**기존 테이블에 컬럼을 추가하지 않는다.** 다음 DB 연결 때 다음 네 테이블이 없으면 생성한다.
기존 운영 DB를 교체하거나 사전 SQL 마이그레이션을 실행할 필요가 없다. API와 Worker를 같은 버전으로 배포한다.

| 테이블 | 내용 |
| --- | --- |
| `imports` | import_id, 실제 owner, 시각, 상태, manifest, job_id, 실패 원인 |
| `import_items` | import_id + item_key, 종류, 원래 ID, 대상 ID, 내용 해시, 신규 생성 여부, 대상 의존 관계 |
| `remote_labs` | 로컬 사용자별 원격 주소·장비·암호화한 개인 키 |
| `remote_pushes` | 로컬 점검 스냅샷 소유자·주소·manifest·원격 import/job ID |

레코드 출처는 `import_items`에서 조인해 읽는다. 원격 DB에 키 원문은 저장하지 않는다.
로컬 원격 키는 기존 작업용 OpenAI 키와 같은 `credentials.seal`(Fernet) 경로를 사용하며
암호화 평문에 로컬 owner를 묶어 다른 사용자의 저장값으로 바꿔치기할 수 없게 한다.
암호 키는 기존 `.work-job-key`를 공유한다. 키 원문을 조회 응답·Job payload·URL·로그에 넣지 않는다.
키 변경 요청의 잘못된 입력도 원문을 되돌려 주지 않는다.

## 수신 API

모든 요청: `Authorization: Bearer rlab_…`. 만료·폐기·계정 허용 정책을 기존 API 키 조회로 검사한다.
다른 owner의 가져오기 이력 조회·삭제는 404다.

| 메서드 / 경로 | 본문 / 응답 |
| --- | --- |
| `POST /api/imports/check` | manifest JSON(최대 4 MiB) → `ok`, `create[]`, `skip[]`, `problems[]`, `warnings[]`, `pdf_mapping`, 쉬운 `message` |
| `POST /api/imports` | `Content-Type: application/zip`의 **ZIP 자체**(multipart 아님) → 202 `{import_id, job_id}` |
| `GET /api/imports` | 키 주인의 최근 가져오기 최대 200건 |
| `GET /api/imports/{id}` | manifest, 상태, 항목별 원래 ID↔대상 ID, 신규/재사용, 의존 관계, 현재 Job |
| `DELETE /api/imports/{id}` | 본인이 만든 항목 삭제. 다른 결과·가져오기·진행 중 Job이 의존하면 409와 이유 |

점검은 manifest만 보고 PDF·크기·설정의 모델/차원·형식·기존 해시를 검사한다.
실제 파일, 벡터 행 수와 차원, SHA-256과 JSON 스키마는 업로드 때 다시 검사한다.
형식 미지원은 점검의 `problems` 및 업로드 422, PDF 등 충족하지 않은 전제는 업로드 409다.
커밋 SHA 차이는 차단하지 않고 경고한다. 파일 검증 후 `remote_import` Job으로 접수하며
화면에는 **원격 가져오기**로 표시한다. Worker가 실행돼야 완료된다.

DB·산출물·매핑은 하나의 쓰기 트랜잭션으로 반영한다. 저장한 벡터로
`index_store.ensure_vector_index` → `vector_store.restore_if_missing`를 호출해 Qdrant를 복원한다.
실패 시 DB 반영을 롤백하고 이번 시도의 새 컬렉션을 정리한다. 큐 실행 중 프로세스가 중단되면
재시작 시 재개한다. DB 반영 직후 중단되어도 완료한 import를 확인하고 Job 완료만 복구한다.
검증 전 임시 파일은 항상 제거하고, 접수된 ZIP은 성공·실패 처리 후 제거한다.
완료 전 프로세스 중단 때는 재개를 위해 접수된 ZIP을 남긴다.

## 로컬 API

일반 브라우저 인증·소유자 규칙을 사용한다. 전송·원격 조회는 서버에서 수행한다.

| 경로 | 역할 |
| --- | --- |
| `GET /api/exports/bundle?items=embedding:ID&items=experiment:ID&device=장비` | 결과와 자동 의존 항목을 묶어 ZIP 다운로드. 응답 후 임시 파일 제거 |
| `GET/PUT/DELETE /api/remote-sync/settings` | 연결 상태 조회·저장·삭제. 조회는 키 대신 `configured`만 반환 |
| `POST /api/remote-sync/check` | `{items:["embedding:ID"]}` → 원격 점검 결과 + 로컬 `push_id` |
| `POST /api/remote-sync/pushes/{push_id}` | 점검한 스냅샷 업로드 → 원격 `import_id`, `job_id` |
| `GET /api/remote-sync/pushes/{push_id}` | 서버가 원격 이력/Job 조회 → 진행률, 원격 작업·결과 링크 |
| `GET /api/remote-sync/provenance?kind=experiment&record_id=ID` | 접근 가능한 결과의 출처 배지 메타데이터 |
| `POST /api/remote-sync/rescore/{experiment_id}` | 로컬 점수를 보존하고 **현재 서버에서** 새 실험으로 재채점 |

미전송 스냅샷은 다음 점검 때 24시간 지난 ZIP을 정리한다. 원격 주소가 점검 때와 달라지면
다시 점검해야 한다. 업로드가 접수된 `push_id`를 다시 호출하면 저장한 import/job ID를 반환한다.
네트워크 응답을 잃고 다시 보낸 경우 원격 이력은 추가될 수 있으나 같은 내용의 결과는 재사용한다.
키 저장·삭제는 브라우저 세션 전용이다. Google 인증이 꺼진 로컬 실행은 기존 신뢰 모델을 따른다.

## ZIP 형식 v1

```text
manifest.json
files/00000.json
files/00001.jsonl
files/00002.npy
...
```

ZIP의 파일명은 `manifest.json` 또는 `files/` + 다섯 자리 숫자 + `.json|.jsonl|.npy`만 허용한다.
실제 아티팩트 경로는 manifest에 별도로 보관한다. 파일을 디렉터리에 풀지 않는다.

manifest의 구조(아래 항목은 설명용이며 해시는 생략):

```json
{
  "format_version": 1,
  "created_at": "2026-11-26T01:00:00+00:00",
  "source": {"git_sha": "40자리 커밋 SHA 또는 null", "device": "민수의 노트북"},
  "uploader": {"owner": "로컬 소유자", "nickname": "참고용 닉네임"},
  "items": [{
    "key": "index:idx_123",
    "kind": "index",
    "original_id": "idx_123",
    "content_hash": "64자리 SHA-256",
    "dependencies": ["artifact:indexes/idx_123/vectors.npy"],
    "files": [{"path": "files/00000.json", "size": 123, "sha256": "64자리 SHA-256"}],
    "settings": {},
    "config_hash": "64자리 SHA-256",
    "embeddings": [{"index": "chunk", "op": "hash", "model": "hash-64", "dimension": 64}],
    "pdfs": [{"filename": "laser_dcpl2508dw.pdf", "sha256": "64자리 SHA-256"}]
  }]
}
```

실제 색인에는 필수 여섯 아티팩트와 파싱·Trace 등 필요한 모든 의존 항목이 들어간다.
`settings`는 색인 pipeline, 실험의 YAML을 객체로 읽은 설정, 버전의 settings, 작업 단계 config다.
`config_hash`는 아래 canonical JSON 규칙의 settings 전체 SHA-256이다.
원래 설정은 manifest.settings에 남는다. dataset_version·모델 메타데이터는 보존한다.
실험의 파일명 참조를 변환한 경우 대상 config_yaml과 pipeline_config_hash는 변환된 설정으로 저장한다.

| 항목 종류 | 내용 |
| --- | --- |
| `parsing`, `chunking`, `embedding`, `search` | LabRun 메타데이터와 payload. 파싱/청크 rows는 별도 JSONL, 저장한 개인 벡터는 기존 base64 float32 형식 |
| `index` | IndexVersionRecord. `indexes/<id>/{chunks,repr,vector_manifest,docs}.jsonl`, `vectors.npy`, `manifest.json`을 의존 항목으로 포함 |
| `experiment` | Experiment + ExperimentNote + NoteRevision, 가능하면 정확한 평가 질문/정답/주석. Run과 색인, 기준 실험도 자동 포함 |
| `run` | Run + EvalResult. Trace와 결과 산출물, 사용 색인/실험도 포함 |
| `trace` | StageTrace. 큰 입력·출력은 원래 JSON/JSONL 산출물 참조를 함께 포함 |
| `work`, `output`, `work_trace` | RagWork, WorkOutput, WorkTrace. 저장된 입력 계보·벡터·단계 결과 포함 |
| `input` | content_ref가 참조하는 InputBlob. 원문의 SHA-256 검증 |
| `artifact` | 기존 저장 바이트 그대로. settings에 category, format, work_id, updated_at |

비아티팩트 JSON은 `{"record": {...}}` 객체다. experiment에는 `notes[]`, `revisions[]`,
`evaluation_cases[]`, run에는 `evaluations[]`가 추가될 수 있다.
LabRun에 JSONL 파일이 있으면 `record.payload.rows`를 분리한 것이며 읽을 때 재결합한다.
허용 ORM 필드와 자료형, 소속 관계, ID, 완료 상태를 검사한다. 알 수 없는 필드·항목은 거절한다.

### 해시와 멱등성

Canonical JSON은 UTF-8, 키 정렬, `ensure_ascii=False`, 구분자 `,`와 `:`, NaN/Infinity 불허다.
파일 SHA-256은 **원본 파일 바이트** 기준이다.

1. 항목 seed: content_hash를 제외한 항목 전체를 canonical JSON으로 해시한다.
   files는 ZIP 안의 경로 대신 `{sha256,size,format}` 목록으로 바꾼다.
2. 각 항목의 자기 자신과 모든 전이 의존 항목을 순회한다(순환도 허용하며 각 항목을 한 번 방문).
3. `{"root": 자기 item_key, "items": {의존 item_key: seed}}`를 canonical JSON으로 해시한 값이 `content_hash`다.
   root를 포함하므로 같은 순환 그룹 안의 서로 다른 Trace가 하나로 합쳐지지 않는다.

따라서 벡터만 달라져도 그 색인·실험의 내용 해시가 달라진다. 내보내기 선택 순서와 ZIP 파일 번호는
내용 해시에 영향을 주지 않는다. 생성 시각·owner·원래 ID 등 **레코드 내용**은 해시 대상이다.
다른 ID로 새로 실행한 실험까지 의미적으로 같다고 합치지는 않는다.

이미 완료한 가져오기에 같은 종류·내용 해시가 있으면 기존 대상 ID를 재사용한다.
개인 버전과 작업은 owner 범위에서 재사용한다. 작업에 속한 Trace/색인도 다른 사람에게 재사용하지 않는다.
기존 원격의 일반 데이터는 가져오기 해시가 없으면 덮지 않고 별도 결과로 저장한다.
일반 레코드 ID 충돌에는 새 ID를 만든다. 개인 작업의 Trace 그룹도 새 ID를 사용한다. **새 색인은 항상 무작위 `idx_import_…` ID**를 사용해
기존 Qdrant 컬렉션과 분리한다. 참조 ID·Trace 그룹·노트 ID·파일명·산출물 경로도 함께 매핑한다.

삭제는 이 import가 **새로 만든** 결과만 대상으로 한다. 재사용한 원격 결과는 지우지 않는다.
다른 import가 같은 결과를 재사용했거나, 일반 실험·실행·작업이 참조하면 삭제를 막는다.
삭제 후에도 가져오기 이력과 원래 ID↔대상 ID 감사 기록은 남기며 상태를 `deleted`로 바꾼다.

## 로컬 점수와 원격 재채점

가져온 실험·Run은 출처 API에서 `score_origin: local`을 반환한다.
실험 목록·상세에서 **로컬 점수**, 버전 카드·실험 상세에서
**로컬에서 가져옴 · 장비 · 실제 업로더 · 커밋**을 표시한다.

가져온 실험 상세의 **원격에서 다시 채점**은 해당 서버에서 별도 Experiment/Job을 생성한다.
묶음에 담긴 원래 질문·정답·평가 주석과 가져온 색인·기존 벡터를 사용하고 원래 지표를 보존한다.
원격에 평가셋 파일이 없어도 질문 원문이 묶음에 있으면 실행할 수 있다.
답 생성은 원격에서 사용할 수 있는 OpenAI 키/모델 설정을 따른다.
질문 전용 실험은 질문 전용으로 재실행하며, 없는 정답을 만들어 내지 않는다.

원래 평가셋이 삭제·변경되어 정확한 질문 세트를 묶지 못한 실험은 이유를 표시하고 재채점을 거절한다.
TODO: 이런 과거 실험을 위한 질문 세트 복구/수동 지정 UI. 또한 원격에 e5 등 질문 임베딩 모델이
설치되어 있지 않으면 저장된 벡터 가져오기는 가능하지만 해당 모델로 검색·재채점할 때 설치가 필요하다.
점검이 모델을 다운로드하거나 외부 API를 호출하지는 않는다.

## 보안 경계

- 인증 필수, 실제 업로더와 owner는 키에서만 결정. 기존 만료·폐기·계정 허용 정책 적용.
- 원격 전송은 HTTPS(HTTP는 localhost/127.0.0.1/::1), 사용자정보·쿼리·fragment·하위 경로 금지.
  리다이렉트·환경 프록시 상속을 끄고 원격 오류의 키를 가린다.
- ZIP을 요청 스트림에서 임시 디스크로 수신. Content-Length와 실제 수신량을 모두 제한.
- ZIP slip, 절대 경로, 역슬래시, 디렉터리, 심볼릭 링크/특수 파일, 중복 파일명, 암호화 ZIP,
  비허용 압축 방식, DB/스크립트 확장자, manifest 밖 파일 거절.
- 최대 10,000 항목/12,000 데이터 파일/4 MiB manifest. 전체 압축 해제 크기와 파일별 크기 제한.
  1 MiB 초과 파일의 200배 초과 압축률을 거절. CRC·SHA-256·내용 해시·의존 관계 재검사.
- JSON 중복 키·비정상 숫자·손상 인코딩·64단계 초과 중첩 거절. ORM 행 스키마·실험 노트 소속·벡터 행/청크/모델/차원 검사.
- NPY 헤더의 shape×dtype 크기를 실제 바이트와 **할당 전에** 비교. float32 2차원만 허용,
  `allow_pickle=False`, 유한 숫자만 허용. 실험 YAML 객체 태그·앵커/별칭 거절.
- 허용 결과 모델만 생성. 키·Job 자격 증명·DB 파일은 가져오지 않고, 업로드한 코드나 프로그램은 실행하지 않는다.

## 검증

`tests/test_remote_sync.py`는 임시 DB·PDF·아티팩트·Qdrant만 사용한다.

- 색인·실험·지표·실험 노트·Trace·벡터 왕복과 동일 검색 순위/점수
- 저장 버전의 파싱→청킹→임베딩 계보, 개인 소유권과 목록 노출
- RagWork/단계 결과/색인 왕복
- 멱등·선택 순서 독립·원래 ID 충돌·기존 데이터 보존
- PDF 누락·다른 파일명의 같은 PDF·모델/차원/형식 불일치
- 인증 없음/만료/다른 owner·기능 끄기·기존 조회 전용 키 정책
- ZIP 경로·확장자·심볼릭 링크·과대 압축·과대 파일·파일 해시·위조 NPY shape·JSON 행의 비허용 필드·벡터만 바뀐 색인 분리
- 의존 import/일반 실험이 있는 삭제 차단·원격 재채점·로컬 점수 보존
- 새 테이블이 없는 기존 DB의 자동 생성·키 암호화/소유자 분리

HTTP 통합 테스트는 ASGITransport를 사용한다. 이 샌드박스에서는 동기 라우트 스레드 실행에서 대기해
전체 HTTP 호출 검증을 완료하지 못했다. 직접 인증 함수, 스트리밍 수신/실제 크기 제한, 잘못된 키 입력의 비노출, 복원 실패 롤백과 도메인 경로는 실행했다.
외부에서 `pytest tests/test_remote_sync.py` 및 전체 pytest/E2E를 실행해야 한다.
Chromium E2E와 실제 두 서버 사이 전송은 이 작업 환경에서 검증하지 않았다.

## 화면에서 연결과 재업로드 확인하기 (Z3)

원격 **설정 → 다른 실험실에서 쓸 개인 API 키**에서 발급하고 복사해요.
로컬 **원격 실험실**에 원격 주소를 넣으면 그 발급 화면으로 가는 링크가 생겨요.
원격 주소·장비·키를 저장한 뒤 **연결 확인**을 누르면 인증된 키 주인의 닉네임과 만료일을 보여 줘요.
연결 값을 다시 저장하면 이전 확인 결과는 지우고 다시 확인해요.

- `GET /api/remote-sync/identity`: 유효한 개인 Bearer 키만 허용해요. `connected`, `nickname`, `expires_at`을 반환해요. 키 원문은 반환하지 않아요.
- `POST /api/remote-sync/connection-test`: 로컬 브라우저에서 저장한 연결로 위 조회를 대신 호출해요. 키가 없는 공개 `/session`의 성공 응답으로 인증을 판단하지 않아요.
- 점검 응답의 `result_link`는 이미 있는 결과를 원격에서 여는 주소예요. 새 항목이 0개면 올리기 버튼을 막고 이 링크를 보여 줘요. 전송 직전에도 재점검해 0개일 때 ZIP을 전송하지 않아요.
- 결과 카드의 **결과 보기** 옆에서 바로 올릴 수 있어요. 가져온 출처 배지는 목록 응답에 함께 실어 처음부터 카드 겉에 보여 줘요.

새 스키마 변경은 없어요. 기존 개인 키 발급 API와 가져오기 메타데이터를 재사용해요.
