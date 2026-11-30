# Golden Search 재현 패키지 설계와 실행

이 문서는 패키지의 포함 범위·복원 방식·실행 명령을 설명한다. 실제 최종 아카이브 생성, 원바이트 복원, API 없는 검색 재실행의 완료 여부는 별도 pack/restore/replay receipt로 확인한다. 합성 fixture 검증과 실제 실험 자료의 검증은 구분한다.

## 포함과 제외

새 패키지는 다음 자료를 독립 실행에 필요한 원래 바이트로 보존한다.

- 전체 app 코드, 관련 scripts/tests, requirements와 최종 보고서·감사 자료.
- v2 파싱 입력 SHA 9d6e2baec4c931e6bf9be063d4466725aec113ca10d4c3a2faf753836cc08f3b.
- idx_4495f37954의 문서·부모/자식 청크·representations·manifest·원래 float32 passage vectors.
- 모든 허용 실험의 build/config, freeze, summary, 전체 cases와 stage traces. 성능에 따른 결과 제외는 하지 않는다.
- 정확한 query-pool NPZ와 JSON, 개발400·평가100·진단43·WB2·추가35 및 관련 진단셋.
- 신규65개 저장 답변의 참조 artifact·스냅숏·원문 대조·렌더. 보관된 trace 바이트와 당시 HTTP/provider 원출력의 존재 여부는 별개다.
- 과거5안과 이후 실험의 코드 버전, 원래 search-signal/context-replay 코드 snapshot.
- 고정 tiktoken 0.12.0 패키지와 o200k_base 공개 캐시·검증 manifest.

**운영 DB, 사용자·인증·캐시 테이블, 전체 SQLite 파일, 환경/키 파일, .git, Qdrant 런타임 저장소, 원본 PDF 바이너리는 포함하지 않는다.** 공개 소스 코드에서 인증을 처리하는 모듈과 공개 tokenizer의 CA 인증서 파일은 자격 증명 자료와 구분하며, 실제 값에 대한 비밀 탐지도 수행한다.

색인 데이터는 이미 격리된 sanitized seed의 index_versions 1행, artifacts 6행, input_blobs 1행만 내보낸다. source DB에 이 세 테이블 외의 테이블이 있으면 거부한다. 운영 DB를 추가로 조회하지 않는다.

보호된 평가100·gold500 및 평가100 query 메타데이터는 bytes-only 대상으로 선언한다. 내용·라벨을 해석하지 않고 원래 바이트를 복사하고 SHA를 기록한다. 평가 진행 중 결과를 보며 파일을 선별하지 않는다.

기존 52,117,100-byte Luna 감사 패키지 SHA 722dcb0328fbee761ebe387623413e3793856710650d3f482fd10cbcef23b1d7은 역사적203답변·당시 파싱 계보의 참조 자료다. 새 패키지로 Round2 검색을 초기화하는 데 기존 아카이브는 필요하지 않다.

## 원본과 실행 의존성

원본 PDF 네 개는 기존 /workspace/brother-rag-lab/data/pdfs에서 제공한다. 파일명·물리 페이지 수·SHA는 allowlist와 BUNDLE_MANIFEST에 기록하고 replay 준비 시 직접 해시 검증한다. 다른 PDF이면 실행하지 않는다.

restored/repo에는 완전한 app/scripts와 평가 데이터를 복원한다. 기존 dev-server의 .venv 또는 동일한 설치 의존성을 사용한다. Python·플랫폼·패키지 버전은 docs/data/golden-search-reproduction-runtime-contract-20261125.json에 기록했다. .venv 전체는 포함하지 않는다. 고정 tiktoken 배포본·캐시는 패키지 안에 있다.

MiniLM 로컬 reranker는 진단43에서 Hit가 23→27로 늘었지만 필수 근거가 46→44/49, 완전 문항이 31→30으로 줄어 기각됐다. wrapper·모델 cache fingerprint·진단 gate·raw 결과를 보존하고 개발400/평가100은 수행하지 않았다. 이 외부 모델 가중치는 선정안 복원 의존성에서 제외한다. 선정안은 기존MMR에 single_known_model과 whole-page top20을 적용하며, 저장 passage/query vectors만으로 실행한다. 모델 다운로드나 생성 API 호출은 하지 않는다.

## 크기와 원바이트 보존

준비 시점의 잠정 파일 목록은 1,184개, 2,877,354,836 bytes였다. 결과가 진행 중이므로 최종 목록과 크기는 final inventory를 따른다. 압축 크기 45–100MiB는 아직 측정하지 않은 계획 범위다.

전체 파일은 SHA256 객체로 중복 제거한다. Passage NPY는 원래 header·행 순서와 float32 행의 정확한 바이트를 보존하며 동일 행만 공유한다. Query NPZ는 zip metadata까지 원래 파일 그대로 보관한다. 양자화·재임베딩·float 변환은 하지 않는다. tar.xz는 LZMA2 64MiB 사전을 사용한다.

BUNDLE_MANIFEST의 files에는 모든 복원 파일의 크기·SHA와 객체 recipe가 있고, raw_trace_index에는 cases/traces/저장 production artifact/query-pool 파일 위치·크기·SHA가 있다. 원래 전체 query JSONL도 바이트 단위로 복원 검증한다.

## 최종 생성 절차

docs/data/golden-search-bundle-allowlist-20261125.json은 preparation 상태에서는 실제 pack을 거부한다. Root가 최종 코드·결과·보고서 완료를 알린 뒤 final 상태, expected_git_head, 정확한 freeze_relative·selected_variants와 최종 필수 파일 목록을 확정한다. 그 뒤에만 아래 명령을 실행한다.

```bash
/workspace/brother-rag-lab/.venv/bin/python scripts/package_golden_search_reproduction.py inventory \
  --allowlist docs/data/golden-search-bundle-allowlist-20261125.json \
  --output docs/data/golden-search-bundle-inventory-20261125.json

nice -n 10 /workspace/brother-rag-lab/.venv/bin/python scripts/package_golden_search_reproduction.py pack \
  --allowlist docs/data/golden-search-bundle-allowlist-20261125.json \
  --require-inventory docs/data/golden-search-bundle-inventory-20261125.json \
  --output artifacts/golden-search-reproduction-20261125.tar.xz \
  --report docs/data/golden-search-bundle-pack-report-20261125.json

/workspace/brother-rag-lab/.venv/bin/python scripts/package_golden_search_reproduction.py restore \
  --archive artifacts/golden-search-reproduction-20261125.tar.xz \
  --destination artifacts/golden-search-byte-verification \
  --hydrate-db \
  --report docs/data/golden-search-bundle-restore-report-20261125.json
```

Inventory 뒤 파일이 바뀌면 pack을 거부한다. 기존 아카이브나 기존 복원 디렉터리는 덮어쓰지 않는다. restore는 모든 원본 크기·SHA를 확인하고 빈 위치에만 세 public 테이블의 최소 DB를 만든다.

외부에서는 아카이브의 RESTORE.py 하나를 꺼내 같은 restore 명령으로 복원할 수 있다. 복원 기능은 표준 라이브러리만 사용하며 tar 경로를 임의로 extractall하지 않는다.

## 새 실제 파이프라인 실행 준비

예를 들어 baseline을 새 격리 workdir에서 실행하는 준비 명령은 다음과 같다. 최종 선정 arm 이름은 BUNDLE_MANIFEST.replay_contract.selected_variants를 사용한다. 여러 arm을 한 번에 준비할 수 있다.

```bash
/workspace/brother-rag-lab/.venv/bin/python scripts/package_golden_search_reproduction.py prepare-replay \
  --restored-dir artifacts/golden-search-byte-verification \
  --repository-root artifacts/golden-search-byte-verification/repo \
  --work-dir artifacts/golden-search-byte-verification/repo/artifacts/offline-replay \
  --source-root /workspace/brother-rag-lab \
  --variants baseline
```

prepare-replay는 최소 DB·build/config·정확한 벡터 풀만 새 workdir에 복사한다. 원래 cases/traces 결과를 실행 위치에 복사하지 않으므로 새 검색 실행과 구분된다. 기존 build.input_path만 새 복원 입력의 경로로 바꾸고 원래 build bytes·변경 전후 SHA를 따로 기록한다. config와 입력 SHA는 그대로다.

원래 freeze는 바이트 그대로 보존한다. 복원 경로 때문에 달라진 build SHA만 반영한 replay-path-rebased-freeze는 별도 파일이며, 원래 app/runner/config SHA 일치도 검증한다. 이는 경로 이동 기록이며 새 튜닝이나 원래 결과의 수정이 아니다. 준비 과정에서 평가100을 재실행하지 않는다.

새 workdir의 replay-prepared.json에 정확한 실제 실행 argv가 기록된다. 선택한 arm의 diagnostic 43문항은 동일한 scripts/run_golden_search_eval.py의 evaluate 경로로 다시 실행한다.

```bash
RAG_SKIP_DOTENV=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
/workspace/brother-rag-lab/.venv/bin/python \
  artifacts/golden-search-byte-verification/repo/scripts/run_golden_search_eval.py \
  --work-dir artifacts/golden-search-byte-verification/repo/artifacts/offline-replay \
  --source-root /workspace/brother-rag-lab \
  evaluate --variant baseline --cohort diagnostic
```

이 실행은 저장 로그를 재표시하지 않고 process_query → run_retrieval → run_post → assemble_context를 다시 실행한다. 최소 DB의 원래 passage vectors로 빈 로컬 Qdrant를 복원하고 정확한 cached query vectors를 사용한다. credential 인수를 주지 않는다. frozen evaluator가 HTTP/socket/생성 API를 막고 누락된 query vector는 오류로 처리한다.

새35문항의 평가 진입점은 scripts/run_golden_latest_traces.py이며 데이터는 별도 추가 진단 코호트다. 개발·진단·추가 질문의 결과와 기존 평가100 결과를 섞지 않는다. 검색 근거 충족과 답변 정확도도 구분한다.

## 과거 코드 버전

docs/data/golden-search-bundle-code-versions-20261125.json은 각 비holdout summary의 app/runner/helper SHA와 실제 current/snapshot 소스 파일을 연결한다. 준비 시점 62개 summary에서 소스가 없는 해시 gap은 0개였다. 과거 버전을 재생할 때는 해당 계약의 소스를 새 복원 checkout에 적용해야 하며 최종 코드의 기본 동작이 같다는 이유로 과거 소스 해시를 대체하지 않는다. 최종 inventory에서 이 목록도 갱신한다.

## 합성 검증

tests/test_golden_reproduction_bundle.py의 13개 검사가 통과했다. Unicode·LF/CRLF JSONL, NPZ 전체 바이트, NPY header/float32 공유 행, 세 테이블 복원, 보호된 평가 fixture 비해석 복사, 준비 상태 pack 차단, 비밀 필드·경로·추가 DB 테이블 차단, inventory 변경·덮어쓰기 차단, PDF SHA 및 freeze 경로 재배치를 검증했다.

이는 작은 synthetic fixture의 검증이다. 실제 전체 패키지의 크기·SHA·원바이트 복원·선정 diagnostic 재생 비교는 final pack/restore/replay receipt에 별도로 기록한다.

