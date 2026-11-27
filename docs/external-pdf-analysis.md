# 외부 PDF 분석 결과 직접 입력

Codex의 Luna 등 외부 도구에서 PDF를 분석한 결과(JSON)를 파싱 단계의 입력으로 쓸 수 있습니다. 서버가 Luna를 호출하는 기능은 아닙니다.

실험 설정의 파싱 단계에 `manual` 연산자(`직접 입력 (외부 PDF 분석)`)를 지정하고 `content`에 아래 형식의 JSON 문자열을 넣습니다.
실행하면 내용은 SHA-256으로 한 번만 저장되고 설정에는 `content_ref`만 남습니다. 결과는 다른 실험처럼 `python -m lab run`으로 실험 기록에 남깁니다.

```yaml
parse:
  op: manual
  params:
    content: '{"pages": [...]}'   # 아래 "Luna가 내보낼 페이지 형식"
```

## Luna가 내보낼 페이지 형식

```json
{
  "pages": [
    {
      "source_file": "laser_dcpl2508dw.pdf",
      "pdf_page": 630,
      "section_path": ["부록", "비품"],
      "blocks": [
        {
          "kind": "table_row",
          "text": "종류: 대용량 토너\n제품 코드: TN2560XL\n예상 출력량: 약 3,000페이지",
          "applicable_models": ["DCP-L2640DW"],
          "conditions": ["기타 국가", "A4/Letter 단면"]
        }
      ]
    }
  ]
}
```

위 내용은 입력 형식 예시입니다. 실제 작업에서는 원본 PDF를 확인해 열 제목, 적용 모델 전체, 지역, 단위, 각주와 절차를 빠짐없이 기록합니다.

- `source_file`: 선택한 PDF의 정확한 파일명. 여러 PDF를 처리할 때는 같은 배열에 문서별 페이지를 넣습니다.
- `pdf_page`: 인쇄 쪽이 아닌 PDF의 실제 페이지, 1부터 시작합니다. 인쇄 쪽과 문서 해시는 원본에서 읽습니다.
- `section_path`: 생략하면 PDF 목차의 경로를 유지합니다.
- `blocks`: 순서가 있는 의미 단위 목록입니다. `paragraph`, `heading`, `table_row`, `procedure`, `warning`, `figure`, `error`를 지원합니다. 표는 행마다 열 제목과 값을 함께 쓰고, 절차는 준비 조건과 전체 단계를 같은 블록에 둡니다.
- `applicable_models`: 해당 블록에 적용되는 모델 목록입니다. 생략하면 문서 기본 모델을 사용하며, 빈 배열은 적용 모델 불명확으로 기록합니다. 본문에 언급된 모델을 무조건 적용 모델로 넣지 않습니다.
- `conditions`: 지역·매체·예외 등 적용 조건. 검색 본문에도 붙습니다.
- 블록의 `section_path`, `group_id`, `bbox`(PDF 좌표 4개)는 선택 사항입니다.
- 구조가 필요 없는 페이지는 `blocks` 대신 `text` 문자열을 입력할 수 있습니다.

미입력 페이지는 기본적으로 자동 파싱을 유지합니다. 모든 페이지를 외부 결과로 채워야 한다면 `parse.params.missing_pages: error`를 지정합니다. 파일명이 맞지 않으면 중단하며, 여러 문서 중 일부만 수정할 때는 `parse.params.unmatched_files: keep`을 지정할 수 있습니다.

외부 결과로 만든 본문과 원본 PDF의 `raw_text`를 함께 보존합니다. 외부 분석의 정확성은 원본과 비교해 검토해야 합니다.

## 청킹 전략

- `chunk.structured`(구조 단위): 구조 블록을 사용해 표 행·절차·경고·오류 항목을 보존합니다. 일반 문단은 목표 크기로 나누며, 섹션·모델·조건이 바뀌면 새 청크를 만듭니다. 긴 의미 단위를 그대로 둘지 크기에 맞춰 나눌지 선택할 수 있습니다. 구조 경계를 보존하려면 이 전략 뒤에 일반 재귀 분할을 추가하지 않습니다.
- `chunk.merge_scoped`(범위를 지키는 병합): 부모·섹션·적용 모델·조건이 같은 작은 청크만 합칩니다. 기본적으로 페이지와 표 행·절차도 보호합니다.
- `parse.layout`(구조 보존) 파싱은 좌표 순서로 글자를 읽고 자동 검출한 표 행마다 열 제목을 붙입니다. 병합 셀·여러 쪽 표·지역별 예외는 원본과 비교하고 필요한 부분을 직접 입력으로 보완합니다.

## 외부에서 정한 청크 입력

청킹 계층의 `steps`에 `op: manual`을 지정하고 `params.content`에 아래 형식의 JSON 문자열을 넣습니다.

```json
{
  "chunks": [
    {
      "source_file": "laser_dcpl2508dw.pdf",
      "pdf_page": 630,
      "text": "청킹 입력 본문에서 그대로 가져온 문구"
    }
  ]
}
```

본문은 정확히 일치해야 하며 같은 문구가 반복되면 `occurrence: 2`처럼 1부터 지정합니다. `text` 대신 페이지 시작 기준 문자 범위 `start`와 `end`를 지정할 수도 있습니다. `start`는 0부터, `end` 위치의 문자는 제외합니다. 앞선 청킹 단계나 부모가 만든 경계를 넘는 입력은 거절합니다.

`params.keep_remaining: true`면 나머지도 구조 단위로 청킹합니다. `false`면 입력한 청크만 남습니다. 분석하면서 본문을 다시 작성했다면 먼저 직접 입력 파싱으로 반영하고 그 본문에서 청크를 지정합니다.

연산자는 `app/operators/`의 registry에 등록됩니다(`app.operators.catalog()`). 두 직접 입력 연산자의 `content` 스키마에는 입력 예시(`x-example`)와 전체 JSON Schema(`x-json-schema`)가 있어 외부 도구도 형식을 확인할 수 있습니다. 입력과 옵션은 설정·캐시·인덱스 버전에 포함됩니다.
