# 검수 묶음 (GPT ↔ Claude 인계)

실험·테스트가 끝나면 결과를 **PR 브랜치의 이 폴더에 함께 커밋**합니다. 검수자(GPT·팀원)는 파일을 따로 받지 않고 GitHub의 PR만 보고 검수합니다.

## 읽는 순서 (검수자)
1. 저장소 루트 [`HANDOFF.md`](../../HANDOFF.md): 지금 누구 차례인지, 어떤 묶음을 볼지
2. 해당 묶음의 `REPORT.md`
3. 근거: `metrics.json`, `failures.csv`, `tests.json`, `env.json`, `logs/`
4. 코드: PR의 diff

## 묶음 구조 `docs/reviews/<YYYYMMDD>-<이름>/`
| 파일 | 내용 |
|---|---|
| `REPORT.md` | 결과 보고서. [`_template/REPORT.md`](_template/REPORT.md)의 13개 절을 모두 채움 |
| `metrics.json` | 실제로 측정한 값만. 보고서 표의 숫자와 일치 |
| `failures.csv` | 실패 사례: `id,target,severity,symptom,evidence,status` |
| `tests.json` | 테스트 명령, 종료 코드, 요약 줄, 실행 시간, **테스트한 커밋 SHA** |
| `env.json` | OS, Python, 주요 패키지 버전, 브랜치, 커밋 |
| `logs/` | 비밀값을 가린 뒤 꼬리만 남긴 실행 로그 |
| 그 밖의 CSV·JSON | 판정에 필요한 사례표 등 (1MB 이하) |

## 만드는 법
```bash
python scripts/review/review_bundle.py init parsing-abcd          # 템플릿 복사
# 코드 변경을 먼저 커밋한 뒤 테스트를 기록 (커밋 안 된 변경이 있으면 거부)
python scripts/review/review_bundle.py test docs/reviews/<묶음> --name "전체 pytest" -- python -m pytest -q
python scripts/review/review_bundle.py check docs/reviews/<묶음>  # 누락·비밀값·SHA 검사
```
`check` 결과:
- 필수 파일과 보고서의 필수 절이 없거나 `<!-- TODO` 자리표시가 남아 있으면 실패합니다.
- 키, 토큰, 이메일, 로컬 사용자 경로가 있거나 금지 형식 파일(`.pdf`, `.npy`, `.zip` 등)이 있으면 실패합니다. 1MB를 넘는 파일도 실패합니다.
- 테스트한 커밋 이후 `docs/reviews/`와 `HANDOFF.md` 밖의 파일이 바뀌었으면 실패합니다. 이때는 테스트를 다시 기록하세요.

PR에서 이 폴더나 `HANDOFF.md`가 바뀌면 GitHub Actions(`review-bundle`)가 같은 검사를 실행합니다.

## 넣지 않는 것
- API 키·토큰·쿠키·`.env`, 계정 이메일, 고객 정보
- 원본 PDF, 쪽 이미지, 파생 청크, 임베딩, DB, 색인
- 공식 Hidden 평가 문항과 정답
- 민감한 원문 로그

증거가 필요하면 **요약**합니다. 공식 PDF의 쪽 번호와 짧은 인용, 그리고 다시 만드는 명령을 남깁니다. 원본은 `scripts/download_pdfs.sh`로 받을 수 있습니다.

## HANDOFF.md 규칙
- 맨 위 `## 차례: GPT|Claude`: 차례인 쪽만 작업합니다. 넘길 때 바꿉니다.
- 항목은 최신이 위에 옵니다. 오래된 항목은 지우지 않습니다.
- 한 항목에는 PR 주소, 검수 묶음 경로, 테스트한 SHA, 요청 사항, `GPT 답변` 칸이 있습니다.
- 실험이나 테스트가 끝날 때마다 해당 PR 브랜치에서 갱신해 함께 커밋합니다.

검수 승인은 main 병합·배포·공식 제출 승인이 아닙니다. 그 작업은 사용자 승인으로만 진행합니다.
