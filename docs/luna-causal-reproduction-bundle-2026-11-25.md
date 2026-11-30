# 격리 실험 재현 묶음 준비

이 문서는 재현 묶음의 설계와 실행 절차를 설명한다. 실제 생성·원바이트 복원·오프라인 파이프라인 재실행 완료 여부는 별도 pack/restore/replay receipt에 기록한다. 최종 결과·보고서·로컬 commit을 확정한 뒤 아카이브를 생성하며, 아래 합성 검증과 실제 자료의 최종 검증은 구분한다.

## 포함 범위

- 초기 git base `959248a0c522d7c9c2ebe32777aff56abecdc05c`와 비교한 허용 코드 patch 및 새 파일 원본. 아직 git에 추가되지 않은 파일은 patch 밖일 수 있으므로 full file도 포함한다.
- 새 교정·역할·provenance 매니페스트와 보고서, 정확한 reconstructed baseline 및 후보 입력, 부모 입력 SHA와 실제 설정.
- 선택된 격리 색인의 문서 스트림, 부모/자식 청크, representations, vector manifests, 원래 float32 passage vectors.
- 고정 query vectors와 각 cohort 메타데이터, 실제 개발/진단/최종 평가의 전체 cases/traces/summary 및 freeze/started 기록.
- 기존 185-run 판정, 별도 workbench 판정·재검증·전체 trace census, 추가 진단 자료. 서로 다른 정확도 분모를 합치지 않는다.
- 기존 generation 6개 및 glyph 3×2 generation의 저장된 messages/provider_response/context/config. 기록되지 않은 HTTP 전송 헤더나 원래 Luna parsing 요청·원출력은 만들어 넣지 않는다.
- 저장 정제 아카이브 4개의 원바이트 snapshot(15,191,925 bytes). 기존 provenance archive SHA와 모두 일치하며 `artifacts/causal-originals/` 및 전용 snapshot manifest로 연결한다. 원래 Luna API 응답으로 표시하지 않는다.
- 원본 PDF는 파일 경로와 SHA만 포함한다. 원문 PDF 파일은 기존 dev-server에서 검증해 사용한다.

운영 DB 전체, 격리 DB 전체, cache/credential/auth 테이블, 환경 파일, 키·토큰, Qdrant 저장소 및 원본 PDF binary는 포함하지 않는다. packager가 읽는 DB는 격리 DB의 허용 index metadata/artifact/input blob뿐이다. 정제 archive4 snapshot은 별도 읽기 전용·정확한 hash-guard query로 준비했다.

## 크기와 압축

설계 시점 inventory의 선택 파일은 약1.87 GB였으며 최종 크기는 최신 inventory와 pack receipt를 따른다. 색인5개의 passage vectors 원본은 63,019,648 bytes/10,257행이다. 행 원바이트 SHA256 중복 제거 후 2,024개 고유행, 12,435,456 bytes다. 원래 NPY header와 행 순서도 보존하므로 quantization이나 재계산 없이 파일 바이트를 정확히 복원한다.

전체 파일은 SHA256 내용 객체로 공유하고 tar.xz/LZMA2의 64 MiB dictionary로 압축한다. 압축 전 계획 범위는 보수적으로 25–60 MiB이며 실제 바이트 크기·SHA256은 pack receipt에 기록한다. 20 MiB를 맞추기 위해 원문·실행 결과를 버리지 않는다. 압축은 최종 평가 종료 후 수행한다.

## 최종 실행 순서

먼저 allowlist의 `isolated_index_databases[].build_files`에 최종 variant가 모두 포함됐는지 확인하고, 최종 세 arm의 holdout summary가 있는지 확인한다. 기록 파일을 변경하지 않는 안정 구간에 아래 명령을 실행한다.

```bash
/workspace/brother-rag-lab/.venv/bin/python scripts/package_causal_reproduction.py inventory \
  --allowlist docs/data/luna-causal-bundle-allowlist-2026-11-25.json \
  --output docs/data/luna-causal-bundle-inventory-2026-11-25.json

/workspace/brother-rag-lab/.venv/bin/python scripts/package_causal_reproduction.py pack \
  --allowlist docs/data/luna-causal-bundle-allowlist-2026-11-25.json \
  --require-inventory docs/data/luna-causal-bundle-inventory-2026-11-25.json \
  --output artifacts/luna-causal-reproduction-2026-11-25.tar.xz \
  --report docs/data/luna-causal-bundle-pack-report-2026-11-25.json

/workspace/brother-rag-lab/.venv/bin/python scripts/package_causal_reproduction.py restore \
  --archive artifacts/luna-causal-reproduction-2026-11-25.tar.xz \
  --destination artifacts/reproduction-byte-verification \
  --hydrate-db \
  --report docs/data/luna-causal-bundle-restore-report-2026-11-25.json
```

Inventory 이후 허용 파일이 바뀌면 pack은 중단한다. 복원은 새 디렉터리에만 허용하며 모든 full query JSONL을 포함한 각 원본 파일의 크기와 SHA256을 대조한다. `--hydrate-db`는 `artifacts`, `index_versions`, `input_blobs` 세 테이블만 새 DB에 만든다. 기존 DB에 합치거나 운영 DB를 수정하지 않는다.

아카이브에는 `BUNDLE_MANIFEST.json`, `RESTORE.py`, 설명 및 SHA256 객체만 있다. 외부에서는 `RESTORE.py` 하나를 꺼내 동일한 `restore` 명령을 사용할 수 있다. tar의 임의 경로를 추출하지 않고 허용 객체와 새 목적 파일만 작성한다.

## 기존 git base와 PDF가 있는 dev-server에서 오프라인 재검증

새 checkout을 위 git base에서 만들고 복원된 `repo/` 파일들을 그 새 checkout에 적용한다. 원본 프로젝트를 덮어쓰지 않는다. 새 replay 디렉터리에 복원된 최소 DB와 각 variant의 `build.json`/`config.json`, 필요한 `query-vectors-*.npz`/JSON을 복사한다. 원래 저장 cases/traces는 따로 보존한다.

복원된 동일 버전 `scripts/run_luna_causal_eval.py`를 새 replay 디렉터리에서, 원래 PDF가 있는 `--source-root`로 실행한다. `--credential-dir`를 주지 않는다. 저장된 query vectors가 누락되면 실행이 거부되고, 평가 중 network connect는 차단된다. Passage vectors로 새 로컬 Qdrant collection은 재생성할 수 있다. 최종 holdout 재현은 같은 freeze와 설정을 유지한 사후 재현이며 새로운 튜닝으로 사용하지 않는다.

Generation 모델 응답은 이 방식으로 다시 생성하지 않는다. 저장된 실제 messages/provider_response를 원문·인용 검증용으로 재사용하며, 새 API 호출 없이 인용 locator replay 및 저장 결과의 수치를 검산한다.

## 검증

합성 시험은 Unicode/공백/LF·CRLF가 들어간 JSONL 원바이트 복원, 두 float32 행렬의 공유 행 중복 제거 및 NPY 원바이트 복원, 세 허용 테이블만의 신규 DB 복원, 자격 증명 필드·금지 파일·경로 탈출 차단, inventory 이후 변경 거부, 기존 복원 경로 덮어쓰기 거부를 검증한다. 결과는 `docs/data/luna-causal-bundle-tests-2026-11-25.json`에 기록한다. 실제 최종 아카이브의 byte 검증 결과는 restore receipt에 별도로 기록한다.

### 새 workdir 준비 및 실제 process_query 재실행 명령

위 `restore --hydrate-db`가 끝난 뒤, 동일한 동결 코드가 있는 checkout에서 다음을 실행한다. `prepare-replay`는 최종 freeze의 app/evaluator SHA, 원본 PDF SHA, 복원 파일 SHA를 검사하고, 새 workdir에 최소 DB·build/config·고정 query vectors만 복사한다. 저장 결과 파일은 복사하거나 덮어쓰지 않는다.

```bash
/workspace/brother-rag-lab/.venv/bin/python scripts/package_causal_reproduction.py prepare-replay \
  --restored-dir artifacts/reproduction-byte-verification \
  --work-dir artifacts/reproduction-pipeline-replay \
  --repository-root . \
  --source-root /workspace/brother-rag-lab \
  --variants baseline combined_v2 combined_v2_depth100_context40

RAG_SKIP_DOTENV=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
/workspace/brother-rag-lab/.venv/bin/python scripts/run_luna_causal_eval.py \
  --work-dir artifacts/reproduction-pipeline-replay \
  --source-root /workspace/brother-rag-lab \
  evaluate --variant combined_v2_depth100_context40 --cohort diagnostic
```

이 명령은 저장된 로그를 재표시하는 것이 아니라 `process_query → run_retrieval → run_post → assemble_context`를 다시 실행한다. 고정 query npz를 사용하고 passage npy로 새 Qdrant를 복원한다. API 자격 증명을 넘기지 않으며, 누락된 query vector가 있으면 호출 대신 오류가 난다. 동일한 방법으로 variant를 바꿔 실행할 수 있다. 실제 자료의 재현 검증은 diagnostic 43문항을 대상으로 하며 필수 근거·Hit/MRR·문맥 청크를 저장 결과와 비교한다. audit31·audit34·control02를 대표 확인하되, 완료 여부와 정확한 비교 결과는 replay receipt에 기록한다. 이 절차 문서 자체는 실행 완료를 의미하지 않는다.
