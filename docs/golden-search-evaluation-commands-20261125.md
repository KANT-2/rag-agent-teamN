# Golden Search Round 2: 평가 명령과 최종 실행 계약

이 문서는 실제 수행한 평가의 순서와 명령을 기록한다. 기존 결과 디렉터리는 보존한다. 재생은 아래 별도 복원 위치에서 수행한다. 앱·평가러너·선정 설정·고정 평가셋은 최종 평가 후 변경하지 않았다.

## 고정 기준

| 항목 | 값 |
|---|---|
| 구현 커밋 | `716101246cb7ad6c184ce4b4998232a2cd3c2700` |
| 최종 선정 설정 SHA256 | `2e928fc8a669e2dcd2500bf151a67300cdc3ac75939ccac14016170fe7d1dd99` |
| 최종 freeze SHA256 | `19ffa3b28f53948805bae2cd6eb491ca7dae83ab80419bdf15e667f05632164a` |
| freeze 완료 시각 | `2026-11-25T11:11:11.312271+00:00` |
| 실제 평가러너 SHA256 | `3aae8b163f16ac761b45f7dfe93c6012c6de73027e3225fd8f4162344cccfbf2` |
| 파싱 입력 SHA256 | `9d6e2baec4c931e6bf9be063d4466725aec113ca10d4c3a2faf753836cc08f3b` |
| 색인 | `idx_4495f37954` |
| 임베딩 | `text-embedding-3-small`, 1,536차원 |
| 평가100 SHA256 | `99a660bca564213eb9eda33fc19671259118ac51bcafdb6545326697a76df255` |

baseline은 기존 질의 정규화·모델 필터·dense30/BM2530·RRF40·MMR·페이지 확장·whole-page 문맥24이다. selected는 탐지된 알려진 모델이 정확히 하나일 때만 검색 텍스트에서 모델 코드를 제거하고 필터는 유지하며, whole-page 문맥을20개로 제한한다. 다른 검색 조건과 색인·본문·passage 벡터는 같다. `cache.enabled=false`는 모든 arm에 동일하게 적용했다.

## 실제 최종 평가 순서

1. 개발400, 진단43, WB2, 신규 trace35에서 후보를 선택했다. 신규 literal 손실의 원본·대체 근거 검토를 완료한 뒤 코드와 설정을 동결했다.
2. `freeze-core.json`을 작성한 뒤 구현 커밋·고정 설정·실행 환경·평가 계약을 덧붙인 별도 `freeze-final.json`을 기록했다. 핵심 코드·설정·데이터의 해시는 두 manifest에서 같다. 최종 freeze 해시와 시각을 parent에게 전달한 뒤에만 이번 round의 평가100 자료를 읽었다.
3. 이전 평가100의 원래 벡터와 이번 round의 exact-input-SHA 캐시를 합쳤다. `final-query-cache-seed.json`은 freeze 이후의 원본 벡터 해시, byte 동일성 확인과 추가 API0을 기록한다.
4. baseline의100개 질의는 전부 캐시를 사용했다. selected는25개를 재사용하고75개만 허용된 임베딩 API로 만들었다. 생성·답변·채점 API는 호출하지 않았다.
5. baseline과 selected를 각각 한 번 실제 파이프라인으로 평가했다. 각 arm의 `holdout-started.json`은 결과를 읽기 전에 독점 생성되며 반복 실행을 거부한다. 완료 후에는 저장 결과의 비교와 해시 검증만 수행했다.

평가100은 이전 round에서 이미 노출된 평가셋이다. 이번 설정 선정에는 다시 열지 않았지만 **새로운 미사용 holdout이라는 주장은 하지 않는다.** 두 arm 결과를 본 뒤 데이터·코드·설정을 튜닝하지 않았다.

아래는 원래 실행 위치와 명령이다. 완료된 원래 디렉터리에 다시 실행하지 않는다.

```bash
EVAL_PY=/workspace/brother-rag-lab/.venv/bin/python
ROUND_ROOT=/workspace/brother-rag-lab/artifacts/.experiments/golden-search-20261125
ROUND_WORK="$ROUND_ROOT/artifacts/golden-search-eval"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1

"$EVAL_PY" "$ROUND_ROOT/scripts/run_golden_search_eval.py" \
  --work-dir "$ROUND_WORK" --source-root /workspace/brother-rag-lab \
  freeze --variants baseline selected --output "$ROUND_WORK/freeze-core.json" \
  --reason 'Selected after development-only comparisons and original-source review; implementation 716101246cb7ad6c184ce4b4998232a2cd3c2700; one known model query policy plus 20 whole-page contexts; no post-final tuning or generation'
```

`freeze-final.json`의 확정 후 임베딩 준비에는 아래 명령을 사용했다. credential 디렉터리는 기존 승인된 키를 읽기 전용 복호화하기 위한 경로이고, 키 값은 결과나 패키지에 저장하지 않았다. 현재 저장된 query pools로 재생할 때에는 이 단계와 credential 인수가 필요 없다.

```bash
"$EVAL_PY" "$ROUND_ROOT/scripts/run_golden_search_eval.py" \
  --work-dir "$ROUND_WORK" --source-root /workspace/brother-rag-lab \
  vectors --variant baseline --cohort holdout --freeze "$ROUND_WORK/freeze-final.json" \
  --credential-dir /workspace/brother-rag-lab/artifacts/prod-20261123-7a5df82

"$EVAL_PY" "$ROUND_ROOT/scripts/run_golden_search_eval.py" \
  --work-dir "$ROUND_WORK" --source-root /workspace/brother-rag-lab \
  vectors --variant selected --cohort holdout --freeze "$ROUND_WORK/freeze-final.json" \
  --credential-dir /workspace/brother-rag-lab/artifacts/prod-20261123-7a5df82

"$EVAL_PY" "$ROUND_ROOT/scripts/run_golden_search_eval.py" \
  --work-dir "$ROUND_WORK" --source-root /workspace/brother-rag-lab \
  evaluate --variant baseline --cohort holdout --freeze "$ROUND_WORK/freeze-final.json"

"$EVAL_PY" "$ROUND_ROOT/scripts/run_golden_search_eval.py" \
  --work-dir "$ROUND_WORK" --source-root /workspace/brother-rag-lab \
  evaluate --variant selected --cohort holdout --freeze "$ROUND_WORK/freeze-final.json"
```

평가 경로는 `process_query → run_retrieval → run_post → assemble_context → build_prompt`이다. Qdrant는 동일한 원래 passage 벡터에서 arm별 새 로컬 저장소를 만들며 exact dense 검색을 사용한다. 메모리 tracer의 결정적 trace ID와 단계 입력·출력, 최종 문맥, 실제 조립한 prompt를 보존했다. `generate_answer`는 호출하지 않는다. 평가 중 socket·HTTP·generation provider를 막고, 누락된 질의 벡터가 있으면 API fallback 없이 실패한다.

## 원래 결과와 API 영수증

최종 baseline 시작은 `11:15:46Z`, selected 시작은 `11:15:51Z`이며 각각100개 case/100개 trace, 오류0이다. `final-freeze-verification.json`은 최종 manifest, 입력, 색인6종, 실제 runtime 색인, 전체 app 코드, 러너, 설정, tokenizer, 고정셋의 무변경을 확인한다. 검증 과정에서 평가를 다시 실행하지 않았다.

| 지표 | baseline | selected |
|---|---:|---:|
| 최종100 Hit@5 | 92/100 | 96/100 |
| 최종100 MRR@5 | 0.7288333333 | 0.7985 |
| 물리 페이지+literal 필수 unit | 100/105 | 100/105 |
| 모든 필수 unit 충족 문항 | 95/100 | 95/100 |
| 정확한 단일 물리 페이지에 귀속된 일치 unit | 100/105 | 100/105 |
| prompt content 평균 o200k_base tokens | 13,384.94 | 11,094.59 |
| 생성한 답변 수 | 0 | 0 |

Hit 개선4건·회귀0건, 모든 rank 변화27건, RR@5 변화25건이다. 필수 unit의 문항별 교환이나 complete 상태 변화는0건이다. 동일5문항의 동일5unit이 양쪽에서 literal 미충족이다. 이 지표는 최종 답변의 사실 정확도나 생성된 인용의 정확도가 아니다.

영수증 `api-usage-ledger-final.json`은 각 prepare 호출에 기록된 HTTP attempt를 한 번씩만 합산한다. 과거 pool의 요청 이력은 중복 합산하지 않는다.

| 범위 | 임베딩 HTTP 요청 | 새 query texts | 공급자 보고 embedding tokens |
|---|---:|---:|---:|
| 개발·진단 | 7 | 403 | 18,148 |
| freeze 이후 최종100 준비 | 1 | 75 | 3,216 |
| Round2 합계 | 8 | 478 | 21,364 |

문서·passage 재임베딩, 답변 생성, 채점 API 호출은 모두0이다. 임베딩 토큰은 제출 답변 사용량 점수와 별도다. 로컬 prompt content token은 청구된 생성 usage가 아니다. 출력 토큰과 chat framing은 별도 가정이 필요하며, 최종 답변 정답률90–95%나 총 생성 토큰10만–20만을 달성했다고 판단하지 않는다.

## 새 격리 복원본에서 실제 검색 재생

패키지 생성·원바이트 복원 절차는 `golden-search-reproduction-bundle-20261125.md`와 pack/restore receipt를 따른다. 다음은 복원 완료 후 baseline과 selected를 새 작업 위치에 준비하는 명령이다. 원래 결과 디렉터리를 실행 위치로 사용하지 않는다.

```bash
RESTORED_ROOT="$ROUND_ROOT/artifacts/golden-search-byte-verification"
REPLAY_REPO="$RESTORED_ROOT/repo"
REPLAY_WORK="$REPLAY_REPO/artifacts/offline-replay"

"$EVAL_PY" "$ROUND_ROOT/scripts/package_golden_search_reproduction.py" prepare-replay \
  --restored-dir "$RESTORED_ROOT" --repository-root "$REPLAY_REPO" \
  --work-dir "$REPLAY_WORK" --source-root /workspace/brother-rag-lab \
  --variants baseline selected \
  --freeze-relative artifacts/golden-search-eval/freeze-final.json

"$EVAL_PY" "$REPLAY_REPO/scripts/run_golden_search_eval.py" \
  --work-dir "$REPLAY_WORK" --source-root /workspace/brother-rag-lab \
  evaluate --variant baseline --cohort diagnostic

"$EVAL_PY" "$REPLAY_REPO/scripts/run_golden_search_eval.py" \
  --work-dir "$REPLAY_WORK" --source-root /workspace/brother-rag-lab \
  evaluate --variant selected --cohort diagnostic
```

원본 PDF 네 개의 hash를 검증하며, 최소 DB에는 `index_versions`, `artifacts`, `input_blobs` 세 public 테이블만 들어간다. API credential은 제공하지 않는다. query NPZ, float32 passage 벡터, 코드, tokenizer가 원래 바이트로 복원된다. 입력 파일 경로만 이동하며 원래 build/freeze bytes와 별도 path-rebased manifest를 함께 보존한다. 이 재생은 저장 결과를 다시 표시하는 작업이 아니라 실제 검색 경로를 다시 실행하는 검증이며, 별도 재현 receipt에 기록한다.

개발400은 `--cohort dev`, WB2는 `--cohort workbench2`로 실행한다. 신규35 진단은 동일 인자에서 진입점만 `scripts/run_golden_latest_traces.py`, cohort는 `new_traces`이다. 재현 패키지 검증은 진단43에서 수행하고 원래 최종100의 두 번 실행 계약을 변경하지 않는다.

## 문항별 추적 파일

- `artifacts/golden-search-eval/comparisons/dev-hit-change-ledger.jsonl`: 개발 Hit 개선34·회귀8, 42행.
- `artifacts/golden-search-eval/comparisons/final100-hit-change-ledger.jsonl`: 최종 Hit 개선4·회귀0, 4행.
- `artifacts/golden-search-eval/comparisons/final100-rank-change-ledger.jsonl`: 최종 rank가 달라진27행.
- `artifacts/golden-search-eval/comparisons/final100-comparison.json`: 동일 미충족5문항과 근거 교환0 확인.
- `docs/data/golden-search-final-evaluation-20261125.json`: 각 코호트 전후 지표·토큰분포·해시·한계.

각 ledger 행에는 question ID, 원래 질문, source_file, 고정 gold 물리 페이지, 전후 rank/trace ID, 일치 필수 unit ID, 완전 충족 여부, 정확한 단일 페이지 일치 unit과 최종 문맥의 물리 페이지가 있다. 고정 gold와 actual trace 필드에서 추출했으며 전체 PDF 사실의 새로운 전수 의미 감사나 답변 정확도 평가를 대신하지 않는다.
