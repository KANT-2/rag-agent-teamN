# 고정 core와 문서 정책의 분리

2026-11-25 구현 기준. 기존 운영 설정의 재현성을 유지하면서, 새 문서와 새 실험을 추가할 때 공통 엔진을 수정하지 않도록 경계를 분리했다.

## 책임과 확장 지점

| 계층 | 책임 | 이번 확장 |
|---|---|---|
| `app/core` | 좌표·문자 범위, 공통 스트림 생성, 벡터·점수 계산, 문맥 렌더링 | 스트림의 page selector/scope detector와 렌더러의 formatter를 받는 일반 인터페이스 |
| `app/pipeline` | 단계 실행, 설정 검증, 인덱스·캐시·작업 연결 | 설정에서 등록된 stream을 선택하고 tokenizer callable을 전달 |
| `app/operators` | 파싱·보정·문서 포함·검색 토큰·프롬프트 정책 | `document_v1`, `kiwi_v3`, `document_qa`, 외부 입력 보존·검증 |
| `app/policies` | 버전이 있는 도메인 규칙과 지시문 | 기존 Brother 모델 규칙 및 프롬프트 |
| 입력 데이터·교정 manifest | 원본 PDF와 실제로 대조한 내용·페이지·출처 교정 | 해시와 정확한 문자열을 포함한 새 입력 버전 |

`core/parsing/models_detect.py`는 과거 import를 위한 호환 진입점이다(외부 입력 보정은 `app/operators/_external_repair.py`). 제품 규칙과 외부 입력 보정 구현은 밖으로 이동했다. 기존 `manual_qa` v1/v2/v3, 기본 토크나이저와 과거 설정은 유지했다. 한 번의 인터페이스 정리 이후 새 정책은 등록·설정으로 확장한다.

## 일반 문서용 시작 설정

`configs/general-documents.yaml`은 일반 문서용 구성이다. 이 설정이 모든 문서에서 가장 높은 정확도를 낸다고 측정한 것은 아니다.

- `parse.op: layout`, `parse.params.scope_policy: none`: 파싱 단계에서 특정 제품명 패턴을 적용 범위로 추론하지 않는다.
- `parse.params.strip_breadcrumb: false`: 일반 본문의 `Home ownership ...` 같은 문장을 기존 매뉴얼의 `Home` 머리말로 보고 지우지 않는다. 이 설정은 본문 보존을 위한 정책 선택이며 core의 과거 동작은 바꾸지 않는다.
- `chunking.stream.op: document_v1`, `chunking.stream.params.scope_policy: explicit`: 입력 블록에 명시된 범위를 사용한다.
- `page_role`로 선언된 `cover/toc/navigation`만 제외한다. 역할이 없는 첫 페이지와 목차가 없는 문서는 보존한다.
- 질의에서는 제품 모델 검출을 하지 않으며, 검색의 모델 필터도 끈다.
- `prompt.op: document_qa`는 특정 브랜드 역할 없이 질문 언어, entity/조건/기간, 표와 단위, 상충 근거, 인용을 다룬다.

파싱 정책과 스트림 정책은 서로 다른 단계다. 일반 문서에서는 위 두 설정을 함께 사용해야 파서가 앞서 수행한 제품 범위 추론도 끌 수 있다. 입력 데이터가 명시적으로 부여한 범위는 계속 사용할 수 있다.

이름이 있는 범위 제목을 사용할 때는 `document_v1`의 `scope_policy: pattern`과 `scope_pattern`을 설정할 수 있다. 예를 들어 `^## (?P<scope>Plan [A-Za-z]+)$`는 서비스 요금제별 설명을 구분한다. 특정 PDF 이름이나 정답 문항을 코드에 추가할 필요가 없다.

## 실제로 선택하는 방법

일반 문서 설정은 명시적으로 선택한다. `lab run`에는 `--config`를 지정해야 하며, `baseline_config()`와 보조 스크립트의 기본 설정은 기존 `configs/baseline.yaml`이다. 새 설정 파일이 추가됐다는 이유로 기존 운영 설정의 정책이 자동으로 바뀌지는 않는다.

### CLI

프로젝트 루트에서 같은 데이터·DB·아티팩트 환경으로 두 명령을 실행한다. 입력 PDF는 현재 환경의 `RAG_DATA_DIR/pdfs`(기본 `data/pdfs`)에 있는 문서다.

```bash
.venv/bin/python -m scripts.build_index --config configs/general-documents.yaml --user general-documents
.venv/bin/python -m scripts.ask "문서에서 확인할 질문" --config configs/general-documents.yaml
```

두 번째 명령은 해당 설정과 데이터로 만든 최신 색인을 찾는다. 특정 빌드 결과를 고정하려면 빌드 출력의 `index_version`을 `--index`로 전달한다. 일반 문서 프로필의 기본 생성·임베딩은 OpenAI 연산자를 사용하므로 기존 프로젝트의 API 설정을 따른다.

### 실험 기록

문서 정책은 실험 설정 YAML에 그대로 적고 `python -m lab run --config`으로 실행한다.

```bash
python -m lab run --config configs/general-documents.yaml --dataset <개발 데이터셋> \
  --title "일반 문서 정책 비교" --hypothesis "명시적 문서 구조를 보존한다" --parent <기준 기록>
```

공유 기록의 `config.yaml`은 `stream`을 포함한 전체 설정을 보존한다. 결과는 `results.jsonl`과 단계 Trace로 확인하고, `lab compare`로 기준 기록과 비교한다. 일반 프로필의 기본 토크나이저 `kiwi_v3`는 한국어 중심 정책이며 모든 언어에서 최선이라고 측정한 것은 아니다.

### 일반 파이프라인과 Portal 제출 계약

`lab run`과 보조 CLI의 일반 문서 처리 경로는 Portal 제출 어댑터와 구분한다. `/agent/invoke`의 현재 `app/submission` 어댑터는 Portal의 공식 본문 PDF 두 개에 대한 문서 ID와 페이지 범위를 사용한다. QSG나 다른 문서의 근거는 이 어댑터의 공식 evidence로 변환되지 않으며, 인정되는 근거가 없으면 Runner는 답변을 보류한다. 따라서 QSG·새 문서의 내용 검증은 실험 기록과 CLI 결과에서 해야 한다. 일반 문서 API가 필요할 때 바꿀 책임은 이 제출 계약을 대체할 별도 어댑터이며, 문서 파싱·청킹 core에 파일별 예외를 넣을 이유가 아니다.

## 이후 변경의 책임

새 문서의 사실·쪽수·번호 교정은 입력 데이터와 검증 manifest에 남긴다. 새 범위 해석, 문서 포함 기준, 어휘 처리, 답변 지시문은 버전이 있는 연산자·정책과 설정으로 추가한다. 공통 문자 오프셋·경계 계산·벡터 계산처럼 여러 문서에서 재현되는 엔진 결함만 core 수정 대상이다.

과거 설정을 재현하기 위한 core의 기본 callback과 호환 import는 남아 있다. 일반 프로필은 새 callback과 `scope_policy: none`으로 제품 범위 추론을 적용하지 않는다. 따라서 이번 작업은 core의 모든 도메인 의존성을 없앴다는 주장이 아니라, 새 문서와 정책을 추가할 때 core에 문서별 분기를 넣지 않아도 되는 경계를 만든 것이다.

## 연산자를 추가하는 방법

등록부의 `stream` 함수 계약은 `fn(document, pages, params) -> DocStream`이다. 새 파일에서 `@operator("stream", ...)`로 등록하면 설정 검사와 연산자 목록에 나타난다. `chunking.stream`은 청킹 설정·인덱스 식별에 포함되므로 정책을 바꾸면 새 색인이 만들어진다.

`chunking.stream`을 생략하면 과거 `skip_front_matter` 동작을 그대로 사용한다. 생략된 새 필드는 직렬화에 추가되지 않아 기존 설정 해시를 바꾸지 않는다. 새 일반 문서 정책의 기본값이 과거 운영 설정에 묵시적으로 적용되지는 않는다.

검색 토큰 정책은 연산자에서 선택하고 인덱스 로더에 callable로 전달한다. 로더는 어휘·언어·문서 이름을 알지 않으며, callable별로 통계 캐시를 분리한다. 새 `kiwi_v3`는 접두사+명사 복합어와 Wi-Fi 표기를 다루고, 기존 `kiwi`는 바이트 단위로 유지했다.

## 외부 LLM Refine 결과의 입력 계약

`manual`은 외부 JSON 입력 방식이다. 사람이 작성했는지, LLM으로 정제했는지를 연산자 이름으로 판단하지 않는다.

`ManualPage.provenance`는 원본 PDF SHA, 원래 산출물 참조·해시, 이전 본문 해시, 선언한 모델과 선언 출처를 담는다. 모델 선언은 실제 provider 실행 영수증과 구분하며, 모르는 프롬프트 해시는 만들지 않는다. `import_metadata`는 외부 검수 이력을 담는 일반 envelope다.

`DocumentPage`는 원문 `raw_text`, 정제 본문 `text`, 검색용 `blocks`, 출처 및 검토 경고를 보존한다. 저장된 text와 blocks의 차이는 서식 차이일 수 있으므로 검토 신호로 기록하며 자동 삭제·대체 근거로 사용하지 않는다. 새 입력의 text/blocks 일관성 검사는 유지한다.

저장된 파싱·임베딩을 재사용하는 경우에도 새 인덱스에 parsed 아카이브를 연결한다. 운영·원본 아티팩트를 수정하지 않고 새 입력과 새 색인을 만든다.

## 교정은 데이터로 관리

`scripts/reconcile_external_parsing.py`는 새 외부 입력과 검증 보고서를 만든다. 네트워크/API/운영 DB를 사용하지 않는다.

- 교정 manifest는 실행 코드가 아닌 데이터다.
- 원본 PDF SHA와 수정 전 페이지 본문 SHA를 확인한다.
- 고유하게 일치하는 문자열·삽입 위치에서만 변경한다.
- 페이지 이동은 조건과 문장을 함께 다루고 물리적 PDF 페이지를 유지한다.
- 기존 구조화 블록을 수정된 텍스트에 그대로 붙이지 않는다.
- 누락된 범위 제목은 원본의 본문 위치가 유일하고 경계가 함께 확인될 때만 삽입한다.
- 여러 범위가 같은 위치를 가리키거나 일부 경계를 확인하지 못하면 페이지 전체의 자동 삽입을 보류한다.
- 숫자의 소수점·부호를 지워 다른 값을 같은 본문으로 맞추지 않는다.
- 범위가 반복되어 발생 횟수가 맞지 않으면 검토 기록을 남긴다.
- 정제 페이지를 원본 추출 페이지로 통째로 대체하지 않는다.

이번 QSG 번호·페이지 귀속 교정은 근거를 가진 입력 manifest에만 있다. 런타임에는 해당 파일명·쪽수·질문의 정답을 조건으로 한 분기가 없다.

## 검증 범위

청구서, 연구 보고서, 사내 규정, 장비 안내문의 합성 예제로 첫쪽·목차 없는 본문·명시적 entity 범위·사용자 패턴·실제 PDF→색인을 검증했다. 실제 일반 프로필을 읽어 `Home ownership ...` 본문이 PDF 파싱과 스트림에 남는 것도 확인했다. 우연히 제품 코드와 같은 형태의 내부 식별자가 있는 회계 문서도 일반 파싱에서 제품 범위로 해석하지 않음을 확인했다.

이 검증은 공통 계약과 정보 보존의 검증이다. 여러 도메인의 실제 문서에서 답변 정확도가 측정되었다는 의미는 아니다. 기존 43개 문항은 Brother 운영 실패에서 선택한 진단 집합이며 일반 문서 평가와 구분한다.


## 병합 청크와 페이지별 인용의 계약

검색 청크는 여러 쪽을 병합할 수 있지만, 그 청크의 첫 쪽을 답변의 근거 쪽으로 간주하지 않는다. `app/pipeline/page_boundaries.py`가 저장된 문서 스트림의 실제 페이지 경계와 문자 오프셋으로 선택된 문맥을 페이지별 인용 단위로 나눈다. 검색 순위·청크·임베딩은 유지하고, 개수·본문 토큰 예산으로 선택한 뒤 인용 단위만 분리한다. 페이지별 라벨과 물리적 PDF 쪽·인쇄 쪽을 프롬프트에 함께 전달하며, 원래 청크 ID는 `citation_source_chunk_id`와 `expanded_from`에 남긴다.

새 색인은 `docs.jsonl`에 `page_starts`와 `page_labels`를 보존한다. 과거 색인은 그 색인을 만든 저장 embed → chunking → parse 계보 또는 자기 index trace의 parsing archive만 사용한다. 전체 문서 본문과 청크 계보가 일치하는 경우에만 경계를 복구한다. 다른 버전의 비슷한 문자열을 찾거나 운영 원본을 덮어쓰지 않는다.

경계를 확정하지 못하면 인용의 `pdf_page`를 비워 두고 `pdf_pages` 범위를 보존하며 `ambiguous_page`로 보고한다. 확정된 인용은 실제 근거 쪽을 기록한다. 문항별 결과의 인용·검증 값은 실험 기록의 `results.jsonl`과 단계 Trace에서 확인한다. Portal 어댑터는 인용 쪽이 미확정인 답변을 보류한다.

이번 `core/validation/citations.py` 변경은 실제로 확인한 공통 오류인 첫 쪽 강제 귀속을 제거하는 수정이다. 페이지 복구·저장 계보·문맥 분리는 pipeline/operator 경계에 있고, 문서별 이름·쪽수·정답 분기는 없다. 단일 페이지 문맥의 기존 라벨·프롬프트·인용 직렬화는 유지한다.

운영 색인의 87개 다중 페이지 청크에서 실제 페이지 경계를 모두 복구했고, 운영 docs/chunks의 해시는 그대로였다. 새 43개 진단 문항의 기존 단일 페이지 문맥과 프롬프트도 그대로임을 확인했다. 전체 기본 테스트 407개, 페이지 UI의 실제 Chromium 검사 6개가 통과했다. 이 구조 검증을 새로운 문서의 답변 정확도 측정과 혼동하지 않는다.
