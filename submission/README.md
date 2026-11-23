# 공식 제출 서버 — Brother RAG Agent (RAG League · N조)

Brother 프린터·복합기 10개 모델의 기술지원 질문에 공식 설명서 PDF 근거(문서·쪽)를 붙여 답하는 RAG Agent입니다.
주최측 Runner가 이 서버의 `GET /health`, `POST /agent/invoke` 를 직접 호출해서 채점합니다 (Portal 공지 621, 규격 v1·v2).

> 저장소 루트의 **Brother RAG Research Lab**(팀 공용 실험실)과는 별개의 독립 폴더입니다.
> 실험실에서 가설·실험 → 잘 나온 설정을 이 제출 서버에 옮기는 식으로 나눠 씁니다.
> 루트의 파일은 건드리지 않고, 의존성·가상환경·색인도 이 폴더 안에 따로 둡니다.
> 아래 명령은 모두 **`submission/` 폴더 안에서** 실행합니다 (`cd submission`).

> **현재 상태 (11/23): 첫 공식 제출 버전**
> PDF → 조각(관련 모델 메타데이터) → 임베딩·BM25 색인 → 검색(A/B/C) → `gpt-6-luna` 답변 생성까지 연결됨.
> 기본 설정: Hybrid(B) + 같은 설명서의 다른 모델 전용 조각 2개 덧붙이기(`CROSS_MODEL_K=2`, [EXP-003](experiments/EXP-003-cross-model-context/card.md)), 캐시 꺼짐.
> 공식 평가 모델: 생성 `gpt-6-luna`, 임베딩 `text-embedding-3-small`. 설정 목록은 `rag_agent/config.py` 의 `EXPERIMENT_SETTINGS`.

## 처리 흐름

1. `rag_agent/product_codes.py` 질문에서 대상 모델 코드를 찾는다 (대상 밖 모델만 있으면 바로 거부)
2. `rag_agent/retrieval.py` 그 모델이 [적용 모델]에 있는 조각만 후보로 검색
   - A `vector`: 임베딩 코사인 / B `hybrid`: BM25 + Vector, RRF(k=60) / C `rerank`: B 후보 20개를 LLM 이 재정렬
   - 모델이 2개 이상이면 모델별로 따로 찾아 RRF 로 합친다
3. `rag_agent/generator.py` 상위 조각 8개로 답변 생성 (JSON: answer, abstained, evidence 번호)
4. `rag_agent/response.py` Runner 형식으로 정리 (`usage` 포함, 규격 v2)

## 조각(청크) 설계 — `rag_agent/ingest/chunker.py`

- 설명서의 주제는 항상 새 쪽에서 시작하고 "Home > ..." 경로와 제목이 있다 → 주제 단위로 묶는다
- 제목 아래 "관련 모델: ..." 줄 → 그 주제의 적용 모델. 없으면 그 설명서의 대상 5개 모델 공통
- 모델 이름으로 된 소제목(예: "MFC-L2800DW/MFC-L2805DW") → 그 아래는 그 모델 전용
- 대상 10종이 하나도 없는 주제·소절(형제 모델 전용)은 색인에서 뺀다
- 조각은 (주제, 소제목, 쪽) 단위, 900자 넘으면 문단 단위로 나눈다 → 조각 하나는 항상 한 쪽(pdf_page)
- 표가 쪽 경계에서 끊기면 조건과 값이 갈라지므로 앞 조각의 마지막 문단(220자 이내)을 다음 조각 앞에 겹쳐 넣는다
- 조각 ID: `문서ID#p<PDF쪽>#<순번>` (예: `MAN-LASER-CVL2508#p622#01`)
- 메타데이터: document_id, chunk_id, applicable_models, document_type, source_url, title, section, pdf_page, printed_page, version, collected_at

## 폴더 구조

```
rag_agent/
  main.py           API 서버 (/health, /agent/invoke), 시간 제한, 요청 로그
  agent.py          질문 하나에 답하는 곳  ← 검색·생성은 여기에
  response.py       응답 형식 안전망 (형식 오류 0점 방지)
  product_codes.py  질문에서 모델 코드 찾기 (대상 10종 / 그 밖의 모델)
  config.py         문서 ID, 대상 모델, 제한값
scripts/
  check_agent.py    응답 형식 검사 (공지 621 기준, 표준 라이브러리만 사용)
tests/              단위 테스트
data/
  manifest.json     PDF 출처·SHA-256·쪽수·수집 시각 (Git에 올림)
  raw/              PDF 원문 (Git 제외)
logs/               요청 로그 (Git 제외)
```

## 처음 설치

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # 그다음 .env 에 API 키를 직접 넣기
```

PDF 2개는 Portal 공지 529의 공식 주소에서 받아 `data/raw/` 에 아래 이름으로 저장하고, SHA-256이 `data/manifest.json` 의 값과 같은지 확인합니다.

- `MAN-INKJET-CVT830.pdf` (잉크젯, 466쪽)
- `MAN-LASER-CVL2508.pdf` (흑백 레이저, 633쪽)

## 색인 만들기 (PDF 받은 뒤 한 번)

```powershell
.\.venv\Scripts\python.exe scripts\build_index.py --chunks-only   # 조각만 (API 호출 없음)
.\.venv\Scripts\python.exe scripts\build_index.py                 # 조각 + BM25 + 임베딩 → index/
```

11/23 기준 조각 1,379개, 임베딩 입력 약 57만 토큰.

## 실험 (서버 없이) — 자세한 방법은 [experiments/README.md](experiments/README.md)

팀 방식: **각자 가설 → 논문 → 실험 → 결과 공유 → 개인마다 잘 된 것 1개 + 안 된 것 1개 발표**.

```powershell
.\.venv\Scripts\python.exe scripts\run_eval.py --name baseline                              # 기준선
.\.venv\Scripts\python.exe scripts\run_eval.py --name rerank --set RETRIEVAL_MODE=rerank    # 설정 한 가지만 바꾸기
.\.venv\Scripts\python.exe scripts\compare_runs.py runs\<기준>.summary.json runs\<실험>.summary.json --out experiments\EXP-001-rerank\report.md
```

- 공통 연습 질문: `eval/practice_v1.jsonl` (38문항, `scripts/make_practice_set.py` 로 자동 생성, 검토 필요)
- 결과: `runs/` 에 질문별 원본(답변, 근거, 검색 후보·점수, 재정렬 전후, 지연, 토큰, 채점 이유) + 지표 요약 (Git 제외)
- 가설 카드 양식: `experiments/TEMPLATE.md`

## 서버 실행

로컬에서 확인할 때:

```powershell
.\.venv\Scripts\python.exe -m uvicorn rag_agent.main:app --host 127.0.0.1 --port 8001
```

제출할 때 (Runner가 접속할 수 있어야 함):

```powershell
# 교실 Wi-Fi KANT_16F: 주소·방화벽 확인 후 0.0.0.0:8001 로 서버 실행 (설정은 바꾸지 않고 안내만 함)
powershell -ExecutionPolicy Bypass -File scripts\start_classroom.ps1
```

- 교실 Wi-Fi `KANT_16F`: `--host 0.0.0.0` 으로 띄우고 Windows 방화벽에서 8001 포트 인바운드를 허용합니다. 제출 주소는 `http://<내 PC IP>:8001`
- 외부: `ngrok http 8001` 같은 터널을 열고 `https://...` 주소를 제출합니다.
- `localhost`, `127.0.0.1`, `0.0.0.0` 주소는 제출할 수 없습니다.

## API 키 (Bearer, 선택) — `rag_agent/auth.py`, `scripts/agent_key.py`

튜터님(Portal Runner)이 우리 `/agent/invoke` 를 부를 때 내미는 **출입증**입니다. **OpenAI 키와 다른 키**입니다.

- 기본은 꺼짐(Portal "인증 없음", 운영진 권장). 키 파일이 없으면 지금처럼 누구나 부를 수 있습니다.
- 켜면 `Authorization: Bearer <키>` 가 맞을 때만 답하고, 틀리면 401 을 돌려줍니다. `/health` 는 검사하지 않습니다.
- 서버에는 키 원문이 아니라 해시만 `secrets/agent_api_key.json` 에 저장합니다 (Git 제외). 키 원문은 발급할 때 화면에 한 번만 나옵니다.
- 서버가 요청마다 키 파일을 다시 읽으므로 발급·재발급·끄기 후 서버를 다시 켤 필요가 없습니다. 지금 상태는 `/health` 의 `"auth"` (`none` / `bearer` / `broken`) 로도 볼 수 있습니다.

```powershell
.\.venv\Scripts\python.exe scripts\agent_key.py status   # 지금 상태
.\.venv\Scripts\python.exe scripts\agent_key.py issue    # 처음 발급 (키 원문이 한 번 나옴)
.\.venv\Scripts\python.exe scripts\agent_key.py rotate   # 재발급 (옛 키 즉시 무효)
.\.venv\Scripts\python.exe scripts\agent_key.py off      # 끄기 (인증 없음으로)
```

켜거나 바꾼 뒤에는 반드시: Portal [Agent 설정] 인증 방식·API Key 를 서버와 똑같이 맞추기 → [연결 확인] → [사전 테스트] 다시 PASS.
둘이 다르면 Portal 호출이 실패해 팀 서버 오류로 처리됩니다. **공식 평가가 진행 중일 때는 재발급하지 않습니다** (제출 시점의 키로 평가·재시도함).

## 응답 형식 검사

제출 전에 반드시 돌립니다. 문제가 있으면 종료 코드 1이 나옵니다.

```powershell
# 로컬 서버를 예시 질문 5개로 검사
.\.venv\Scripts\python.exe scripts\check_agent.py

# 질문 파일로 검사 (["질문", ...] 또는 [{"question": "..."}] 형태의 .json, 또는 .jsonl)
.\.venv\Scripts\python.exe scripts\check_agent.py --questions dev_questions.json

# 제출할 주소로 검사 (주소 규칙까지 확인)
.\.venv\Scripts\python.exe scripts\check_agent.py --base-url https://xxxx.ngrok-free.app --submit
```

검사 항목은 `/health` 200 + `{"status":"ok"}` (10초 안), 상태 코드 200, JSON, 64KB 이하, `answer` 비어 있지 않음, `evidence` 배열, `document_id` 문자열, `pdf_page` 정수 또는 null, `abstained` true/false, `retrieved_chunk_ids` 최대 20개, 60초 제한, 리다이렉트 없음입니다. 질문별 응답 시간과 평균·P50·P95도 보여 줍니다.

## 단위 테스트

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 서버가 지키는 규칙 (바꿀 때 주의)

- 어떤 요청이 와도 HTTP 200과 정해진 형식으로 답합니다. 본문이 JSON이 아니어도, 내부 오류가 나도, 50초를 넘겨도 "찾을 수 없음" 거부 답변을 돌려줍니다. 4xx와 형식 오류는 0점이기 때문입니다. (예외: API 키를 켰는데 키가 없거나 틀린 요청만 401)
- `/health` 는 LLM을 부르지 않고 바로 답합니다.
- 응답은 마지막에 항상 `rag_agent/response.py` 를 거칩니다. 그래서 `agent.py` 는 아래 형식의 dict만 돌려주면 됩니다.
- 질문 사이에 정보를 기억하지 않습니다 (앞 질문 기억 금지).

`agent.answer_question()` 이 돌려줄 값:

```python
{
    "answer": "MFC-L2805DW의 피크 소비 전력은 약 920 W입니다.",
    "evidence": [{"document_id": "MAN-LASER-CVL2508", "pdf_page": 622, "title": "소비 전력"}],
    "abstained": False,
    "retrieved_chunk_ids": ["MAN-LASER-CVL2508#p622#01"],  # 검색 1위부터, 최대 20개
    "meta": {...},  # 응답에는 안 나가고 로그에만 남음
}
```

`pdf_page` 는 설명서에 인쇄된 쪽번호가 아니라 **PDF 파일 기준 1부터 세는 번호**입니다. `evidence` 는 앞 5개만 채점합니다.

## Git에 올리면 안 되는 것

PDF 원문, PDF로 만든 청크·임베딩·색인, 요청 로그(비공개 평가 질문이 남음), `.env` 와 API 키, `secrets/` (Agent API 키 해시).
`.gitignore` 에 이미 넣어 두었습니다. 저장소는 Private이어야 합니다.
