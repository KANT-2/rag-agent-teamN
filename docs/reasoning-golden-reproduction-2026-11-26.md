# Reasoning Golden 실험 재현 — 2026-11-26

## 1. 재현할 결과와 최종 결정

이 문서는 저장된 실제 실행·채점의 **오프라인 재집계**와, 같은 고정 설정으로 **새 API 응답을 만드는 별도 반복 실행**을 구분한다. 작업 기준은 `/workspace/brother-rag-lab/artifacts/.experiments/golden-search-20261125`, 브랜치 `audit/golden-search-20261125`, 시작 HEAD `af2c9dd0734082fc52a0e2d434d7b980b3d981f1`이다. 최신 변경을 되돌리거나 기존 결과를 덮어쓰지 않는다.

활성 개발 40문항에서는 기준 34/40, A 37/40, B 35/40이었다. A는 정답 개선 3건·회귀 0건, 생성 토큰 +1.2038%로 개발 단계에서 선택되었다. 그 선택과 설정을 동결한 뒤 고정 20문항을 각각 한 번 생성한 결과는 **기준 17/20, A 15/20, 개선 0건·회귀 2건**이었다. 개발 선택 기록은 A로 유지하지만, 실제 사용 권고는 **기존 기준 파이프라인 유지**이다. 고정 평가 결과로 B를 대신 선택하거나 설정·문항·판정 기준을 다시 조정하지 않았다.

근거는 다음 보존 파일에 있다.

- [실험 결과 보고서](reasoning-golden-search-results-2026-11-26.md)
- [개발 선택](../artifacts/reasoning-golden-20261126/selection.json), [최종 사용 권고](../artifacts/reasoning-golden-20261126/decision-final.json)
- [활성 개발 40 재검토](../artifacts/reasoning-golden-20261126/dev-active40-reviewed.json), [고정 20 재검토](../artifacts/reasoning-golden-20261126/holdout20-reviewed.json)
- [고정 20 비용 감사 v2](../artifacts/reasoning-golden-20261126/analysis/holdout-cost-audit-v2.json), [기존 100 검색 회귀](../artifacts/reasoning-golden-20261126/analysis/direct100-regression.json), [전체 호출 장부 감사](../artifacts/reasoning-golden-20261126/analysis/globalbudget-final.json)

기존 고정 100문항은 검색만 실행했다. 두 방식 모두 Hit@5 96/100, MRR@5 0.7985, 최종 문맥의 전체 필수 근거 충족 95/100이었다. 이 범위의 답변 생성 수는 0이며 답변 정답률은 `null`이다.

## 2. 보존 위치와 고정 해시

아래 명령은 모두 저장소 루트에서 실행한다.

```bash
cd /workspace/brother-rag-lab/artifacts/.experiments/golden-search-20261125
set -euo pipefail
export REASONING_PYTHON=/workspace/brother-rag-lab/.venv/bin/python
export REASONING_SAVED=artifacts/reasoning-golden-20261126
```

| 자료 | SHA-256 |
|---|---|
| 활성 개발 `data/eval/reasoning_20261126/dev-v2.jsonl` | `8185fcd87521bc709b4db04fda383d2ed82125d79a8ecc9af67df69682c809d7` |
| 고정 평가 `data/eval/reasoning_20261126/holdout.jsonl` | `d88ddcd178c73db6d6b693cd13ce86a76df715deb87f09707d1ff55508af8a39` |
| 기존 고정 100 `data/eval/golden_500_holdout_20261125.jsonl` | `99a660bca564213eb9eda33fc19671259118ac51bcafdb6545326697a76df255` |
| `scoring-policy.json` | `563a7e3b4c041f1426237ee26e438e22ab82da4a9a1a2b6dc3523d4f6aec8d7a` |
| `budget.json` | `97e7f1479d8ae7ffbea9abe99bd5514e2cb0f371fbfc9aa07a5f21aa6b4ca3fd` |
| `freeze-final.json` | `eb394ff539dd697d9d950cc56b8c6126b5014e34ae576ab917e9ff56fe9ba8bd` |
| 기준 `configs/baseline.json` | `2e928fc8a669e2dcd2500bf151a67300cdc3ac75939ccac14016170fe7d1dd99` |
| A `configs/a.json` | `3ca0a74410d4a25f0be84712b0e5a25a58ef545040d6ddb6eaaec7f4bc1c6191` |
| B `configs/b.json` | `751688f8e2aa681608f9bbf698403abc282a3719005393794247475369ae7780` |

마지막 여섯 파일의 기준 경로는 `$REASONING_SAVED`이다. 최종 동결에는 코드·데이터·정책·설정 등 184개 파일의 해시가 있다. 데이터 계보와 제외 문항은 [데이터 README](../data/eval/reasoning_20261126/README.md)를 따른다.

### 압축된 실제 실행 기록

디스크 사용량을 줄이기 위해 **598개, 302,348,322바이트**의 새 실행 기록을 **7,734,192바이트**로 압축했다.

- 아카이브: `artifacts/reasoning-golden-run-records-20261126.tar.xz`
- SHA-256: `34a60ce3eaa5a4023996c9cd8a4350f7e78c2a880b94257352a245ad7e68bcf5`
- 파일 목록: 같은 이름 뒤에 `.inventory.json`
- 검증 명세: 같은 이름 뒤에 `.manifest.json`
- 삭제 장부·완료 기록: 같은 이름 뒤에 `.prune-events.jsonl`, `.prune-summary.json`

모든 압축 멤버를 원본과 바이트 단위 및 SHA로 대조한 뒤 그 598개 원본 기록 파일만 삭제했다. 원래 논리 경로는 아카이브에 보존되어 있다. 대상은 새 작업의 `baseline/`, `a/`, `b/`, 교체 문항 작업의 동일 세 디렉터리, `review-packets/`였다. 기존 실험 1,309개 파일, 새 골든·설정·동결·원본 렌더·채점·분석·보고서·코드는 이 정리 대상이 아니다.

## 3. 아카이브 검증, 복원, 다시 정리

원본 기록이 삭제된 상태에서도 보존된 inventory·manifest·prune 장부로 모든 멤버 SHA를 검증할 수 있다.

```bash
sha256sum artifacts/reasoning-golden-run-records-20261126.tar.xz
"$REASONING_PYTHON" scripts/archive_reasoning_run_records.py --verify-only
```

첫 명령의 SHA가 위 값과 같아야 한다. 복원 전에는 아카이브의 논리 경로에 별도 변경 파일이 없는지 확인한다. 아래 코드는 기존 파일을 덮어쓰지 않도록 남아 있는 원본 파일을 먼저 거부한다. 임의로 기존 결과를 지우고 통과시키지 않는다.

```bash
"$REASONING_PYTHON" - <<'PY'
from pathlib import Path
import json
inventory = json.loads(Path('artifacts/reasoning-golden-run-records-20261126.tar.xz.inventory.json').read_text())
conflicts = [x['path'] for x in inventory['files'] if Path(x['path']).exists() or Path(x['path']).is_symlink()]
if conflicts:
    raise SystemExit('Restore paths already exist; verify/use those files instead of overwriting: ' + str(conflicts[:10]))
print('Restore paths are clear:', len(inventory['files']))
PY

tar -xJf artifacts/reasoning-golden-run-records-20261126.tar.xz
"$REASONING_PYTHON" scripts/archive_reasoning_run_records.py --verify-only
```

복원은 약 302MB의 원본 기록 공간이 필요하다. 오프라인 검토를 끝낸 뒤 다시 같은 검증된 기록만 정리하려면 다음 명령을 사용한다. 실행 중인 생성·검색·채점 작성 작업이 모두 끝나 있어야 한다.

```bash
"$REASONING_PYTHON" scripts/archive_reasoning_run_records.py --prune
```

`--prune`은 기존 아카이브 SHA와 모든 멤버를 다시 검증하고, 각 파일을 삭제 직전에 재해시한다. 명세 밖 파일·디렉터리는 삭제하지 않는다. 새로 만든 재집계 결과는 아래처럼 `analysis/`의 새 디렉터리에 저장하므로 이 정리 범위에 들어가지 않는다.

## 4. 저장된 답변과 채점을 오프라인으로 재집계

먼저 3절대로 기록을 복원한다. 이 절은 네트워크·모델 호출·인덱스 재구축이 필요 없다. 새 출력 디렉터리를 사용하며 기존 보고서를 덮어쓰지 않는다.

```bash
export REASONING_OFFLINE=artifacts/reasoning-golden-20261126/analysis/reproduced-offline-001
mkdir "$REASONING_OFFLINE"

"$REASONING_PYTHON" scripts/review_reasoning_outputs.py summarize \
  --dataset data/eval/reasoning_20261126/dev-v2.jsonl \
  --phase dev --arms baseline a b \
  --grades \
    "$REASONING_SAVED/grades/baseline-dev-merged.jsonl" \
    "$REASONING_SAVED/grades/candidates-dev80-merged.jsonl" \
    "$REASONING_SAVED/grades/replacement04r-merged.jsonl" \
  --output "$REASONING_OFFLINE/dev-active40-reviewed.json"

"$REASONING_PYTHON" scripts/review_reasoning_outputs.py summarize \
  --dataset data/eval/reasoning_20261126/holdout.jsonl \
  --phase holdout --arms baseline a \
  --grades "$REASONING_SAVED/grades/final-holdout40-merged.jsonl" \
  --output "$REASONING_OFFLINE/holdout20-reviewed.json"

"$REASONING_PYTHON" scripts/audit_reasoning_costs.py \
  --phase dev --arms baseline a b \
  --dataset data/eval/reasoning_20261126/dev-v2.jsonl \
  --addenda "$REASONING_SAVED/development-addenda.json" \
  --output "$REASONING_OFFLINE/dev-active40-cost-audit.json"

"$REASONING_PYTHON" scripts/audit_reasoning_final_outputs.py \
  --output-dir "$REASONING_OFFLINE/final-audits"
```

개발 재집계는 39개 원래 문항과 `reason-inkjet-dev-04r`의 새 답변을 사용한다. `development-addenda.json`이 교체 답변 SHA를 검증하고, 기준 레이저 20문의 초기 스키마 오류는 보존된 `baseline/dev/repair-map.json`으로 성공한 실행에 연결된다. 기존 오류 파일이나 제외 문항의 채점을 삭제하지 않는다.

저장된 병합 채점의 SHA는 다음과 같다.

| 병합 채점 파일 | SHA-256 |
|---|---|
| `baseline-dev-merged.jsonl` | `06bc8897a1c2580da4e96a645890b3f09155b8d4f1ba8ecad189d303b851cfbf` |
| `candidates-dev80-merged.jsonl` | `1b357fa9f9a4219946b627c982bea4e725670479ed696399e784158c344ff3f3` |
| `replacement04r-merged.jsonl` | `c648c11da78bd4a5ec5ea3689de9e6720ae9b1f3f5520440953247718d5bb484` |
| `final-holdout40-merged.jsonl` | `8590c4eba04ef3860c54869d271c85eebd54b56fac0d04a9eb2135a83e1c47df` |

재집계기는 채점에 묶인 실제 답변 파일 SHA와 인용 발생 개수를 검사한다. 생성 시각 같은 재집계 메타데이터는 달라질 수 있지만, 저장 답변에 대한 문항별 판정과 분모·지표는 같아야 한다. 채점 방식은 동결 rubric을 적용한 AI 보조 의미 평가이며 공식·독립 인간 검증 점수로 바꾸어 표현하지 않는다.

최종 감사 출력은 `holdout-cost-audit-v2.json`, `direct100-regression.json`, `globalbudget-final.json`이다. 기존 100문항 감사의 직접 원천은 복원된 `baseline/direct100/retrieval/*.json`, `a/direct100/retrieval/*.json`, 각 `retrieval-summary.json`, 공유 `usage-events.jsonl`이다. 실제 생성 답변이 없으므로 답변 정답률은 계산하지 않는다. Hit@5와 전체 근거 충족률은 별도 항목이다.

현재 장부를 다시 읽는 비용 감사는 최종 172회 생성·7회 임베딩을 모두 센다. 개발 단계 당시의 비용 감사 스냅숏은 그 시점까지의 사용량만 포함하므로, **단계별 답변 비용**과 **전체 장부 스냅숏 시점**을 구분한다. 고정 20에서는 A도 실제 검색을 별도 실행했으며 검색 시간 재사용 건수는 0이다. 개발 단계 A의 검색 시간 재사용 설명을 고정 평가에 적용하지 않는다.

## 5. 새 실제 API 반복 실행의 의존성

이 절은 저장 답변의 복원이 아니라 비용이 발생하는 **새 실험**이다. 이번 완료 실험의 장부·예산을 초기화하지 않는다. 별도 실행 승인을 가진 새 실행에서만 새 work-dir과 별도 장부를 사용한다. 모델 응답은 동일 이름·설정에서도 달라질 수 있으며, 새 응답은 새롭게 채점한다. 이미 관찰한 고정 20의 반복 실행을 새 미공개 평가셋의 증거로 취급하지 않는다.

기존 파이프라인의 기준은 `idx_4495f37954`, 입력 SHA `9d6e2baec4c931e6bf9be063d4466725aec113ca10d4c3a2faf753836cc08f3b`이다. 재현은 같은 public-only seed와 벡터를 사용한다.

| 의존성 | SHA-256 / 역할 |
|---|---|
| `$REASONING_SAVED/seed.sqlite3` | `7422c1c6b5489e6736c1f36811eccbeaa8c3760b13335b94c80361f3baebb6af` — public 3개 테이블만 포함 |
| 기존 격리 seed `artifacts/golden-search-eval/lab.sqlite3` | `8002b152aa645bda9c655e1c74ad4618a7e96ae717af8b0ec7339a4d7160b4d6` |
| 기존 재현 묶음 `artifacts/golden-search-reproduction-20261125.tar.xz` | `eb63370a2fe341ddecf36b1e2ae39533d5c565ff9f75a3db1df262f0ee287c32` — 64,365,720바이트 |
| 실행 환경 명세 `docs/data/golden-search-reproduction-runtime-contract-20261125.json` | `869a01dc29bb278f0ab4cb46b1a2c4a579a5d59be62e5d7b4110a8b69c50e42a` |
| 주 벡터 풀 `vectors/pool.npz` | `57c550d7bcd8eea892e51f8e27225cfbafe358171914991e200923497e431600` — 1,118개 |
| 교체 작업 `development-addendum-04r/vectors/pool.npz` | `1f8a1367b7d873ed78408dddb73152ca86c0961bab28c45d24eb98b1eff624be` — 924개 |
| 기존 100 질의 풀 `artifacts/golden-search-eval/vectors/holdout.npz` | `4171834f5ff4bf01263f12d645d3a36e4ee7a4dec2d1763ca017be85a41449fb` |

주 풀과 교체 풀의 공통 923개 입력은 벡터 바이트가 같으며 합집합은 1,119개다. 정규화된 임베딩 입력 SHA를 키로 사용한다. NPZ를 합친 파일 자체의 SHA는 새로 기록하고, 기존 배열의 dtype·shape·바이트를 바꾸지 않는다.

원본 PDF는 `/workspace/brother-rag-lab/data/pdfs/`에서 제공한다. 다음 네 파일은 기존 검색 인덱스의 원본 의존성이며 새 실행 기록 아카이브에 중복 복사하지 않는다.

| PDF | SHA-256 |
|---|---|
| `inkjet_dcpt830dw.pdf` | `8887de50224f50958ce4652873feb1761904176854e3f70517e6710a9d401287` |
| `laser_dcpl2508dw.pdf` | `b53fe97856ebb4cf5c7c1a1f0c21893452bd70337363a4e16e4f5b64e0992280` |
| `QSG-INKJET-CVT830.pdf` | `9c48b9b77861f38384c260dc3156bbc616ab35d113d21de8aad74b7b90891c10` |
| `QSG-LASER-CVL2480.pdf` | `46ae3f930e39901434c11ebaf7dd18d31102f2bff567b783cf2aa074eb1ee43b` |

현재 작업트리에서는 보존된 seed·pool을 그대로 재사용한다. 이 의존성이 없는 다른 환경에서는 [기존 Golden 검색 재현 문서](golden-search-reproduction-bundle-20261125.md)의 검증된 restore/hydrate 절차와 원본 PDF 제공 조건을 먼저 충족한다. 새 7.7MB 실행 기록 아카이브가 전체 코드·색인·PDF의 독립 배포 묶음인 것으로 간주하지 않는다. 운영 DB나 인증 자료를 대체 seed로 사용하지 않는다.

### 새 디렉터리 준비: 같은 설정, 같은 seed, 저장 임베딩 합집합

다음 준비 코드는 API·인덱스를 로드하지 않는다. 새 이름을 선택하고, 이미 있는 디렉터리는 거부한다. seed는 같은 파일시스템의 hardlink로 공유하여 28MB를 다시 복사하지 않는다. 실행 중 수정되는 runtime DB는 실행기가 별도로 만든다.

```bash
export REASONING_REPLAY=artifacts/reasoning-golden-replay-20261126-001

"$REASONING_PYTHON" - <<'PY'
from pathlib import Path
import datetime, hashlib, json, os, shutil
import numpy as np
root = Path.cwd().resolve()
saved = root/'artifacts/reasoning-golden-20261126'
fresh = (root/os.environ['REASONING_REPLAY']).resolve()
assert fresh.parent == root/'artifacts'
assert fresh.name.startswith('reasoning-golden-replay-')
assert not fresh.exists(), 'Use a genuinely fresh work-dir'
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
fixed = json.loads((saved/'freeze-final.json').read_text())
for name, expected in fixed['files'].items():
    p = Path(name) if Path(name).is_absolute() else root/name
    assert sha(p) == expected, name
for name, expected in json.loads((saved/'manifest-start.json').read_text())['source_pdfs'].items():
    assert sha(Path(name)) == expected, name
pins = {
    saved/'configs/baseline.json': '2e928fc8a669e2dcd2500bf151a67300cdc3ac75939ccac14016170fe7d1dd99',
    saved/'configs/a.json': '3ca0a74410d4a25f0be84712b0e5a25a58ef545040d6ddb6eaaec7f4bc1c6191',
    saved/'configs/b.json': '751688f8e2aa681608f9bbf698403abc282a3719005393794247475369ae7780',
    saved/'seed.sqlite3': '7422c1c6b5489e6736c1f36811eccbeaa8c3760b13335b94c80361f3baebb6af',
    saved/'vectors/pool.npz': '57c550d7bcd8eea892e51f8e27225cfbafe358171914991e200923497e431600',
    saved/'development-addendum-04r/vectors/pool.npz': '1f8a1367b7d873ed78408dddb73152ca86c0961bab28c45d24eb98b1eff624be',
    root/'artifacts/golden-search-eval/vectors/holdout.npz': '4171834f5ff4bf01263f12d645d3a36e4ee7a4dec2d1763ca017be85a41449fb',
}
for p, expected in pins.items():
    assert sha(p) == expected, str(p)
fresh.mkdir()
files = dict(fixed['files'])
for name in ['state.json', 'budget.json', 'scoring-policy.json',
             'configs/baseline.json', 'configs/a.json', 'configs/b.json']:
    src, dst = saved/name, fresh/name
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    assert sha(src) == sha(dst)
    files[str(dst.relative_to(root))] = sha(dst)
os.link(saved/'seed.sqlite3', fresh/'seed.sqlite3')
files[str((fresh/'seed.sqlite3').relative_to(root))] = sha(fresh/'seed.sqlite3')
pool = {}
for src in [saved/'vectors/pool.npz', saved/'development-addendum-04r/vectors/pool.npz']:
    with np.load(src, allow_pickle=False) as archive:
        for key in archive.files:
            value = archive[key]
            assert len(key) == 64 and value.shape == (1536,) and np.isfinite(value).all()
            if key in pool:
                assert pool[key].dtype == value.dtype and pool[key].tobytes() == value.tobytes(), key
            else:
                pool[key] = value
(fresh/'vectors').mkdir()
np.savez_compressed(fresh/'vectors/pool.npz', **pool)
prepared = {
    'created_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'source_pins': {str(p.relative_to(root)): h for p,h in pins.items()},
    'initial_merged_pool_sha256': sha(fresh/'vectors/pool.npz'),
    'unique_inputs': len(pool), 'credential_copies': 0,
    'original_run_records_copied': False,
    'purpose': 'Separate fixed-configuration repetition; original selection/grades/results remain immutable',
}
with (fresh/'replay-preparation.json').open('x') as f:
    json.dump(prepared, f, ensure_ascii=False, indent=2)
files[str((fresh/'replay-preparation.json').relative_to(root))] = sha(fresh/'replay-preparation.json')
for name, arms, final in [('freeze-dev.json', ['baseline','a','b'], False),
                          ('freeze-final.json', ['baseline','a'], True)]:
    manifest = {'created_at_utc': prepared['created_at_utc'], 'files': files,
                'allowed_arms': arms, 'final': final,
                'selected_arm': 'a', 'configuration_reproduction_only': True,
                'original_final_freeze_sha256': sha(saved/'freeze-final.json')}
    with (fresh/name).open('x') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
print({'work_dir': str(fresh), 'saved_vectors': len(pool), 'api_calls': 0})
PY
```

이 준비는 원래 답변·시작 마커·사용량 장부·채점·복구 맵을 새 실행 경로에 복사하지 않는다. `state.json`의 기존 `source_work_dir`는 기존 100의 벡터 참조를 위해 유지한다. 원래 완료 실험의 예산 사용량을 새 작업 이름으로 숨기거나 재설정하는 용도로 사용하지 않는다.

### 모델·예산·일회 실행 조건

생성은 `gpt-6-luna`, temperature 미지정, 요청당 최대 출력 16,000토큰, 숨은 재시도 없음이다. 임베딩은 `text-embedding-3-small`, 1,536차원이다. 검색 기준은 dense30/BM25-30, RRF, 기존 MMR, 부모 페이지 확장, 최종 20쪽이며 A는 답변 프롬프트만 변경한다.

복사한 예산 상한은 생성 HTTP 240회, 임베딩 HTTP 128회, 생성 입력 4,000,000토큰, 출력 640,000토큰, 임베딩 25,000토큰이다. 금액 단가가 없으므로 USD는 계속 미상이다. 요청 전에 최대 출력까지 예약하고, 미확인 사용량은 예약량으로 보수 계산한다. 결과를 본 뒤 상한을 늘리지 않는다.

실행기는 기존 출력·시작 마커를 덮어쓰지 않으며 동일 입력의 중복 HTTP 시도를 거부한다. 고정 평가 재시도·복구 기능은 없다. 아래 `vectors` 명령에는 자격 증명을 전달하지 않으므로, 저장 벡터가 부족하면 재임베딩 대신 중단한다. `retrieve` 단계의 외부 HTTP도 차단된다.

생성에만 기존의 승인된 자격 증명 디렉터리를 외부 참조로 제공한다. 실행기 `--credential-dir`은 기존 자격 증명 연결 방식을 사용하며, 자격 증명 파일이나 운영 DB를 새 작업·재현 묶음에 복사하지 않는다.

```bash
export REASONING_CREDENTIAL_DIR=/path/to/authorized-existing-credential-directory
test -d "$REASONING_CREDENTIAL_DIR"
export OPENBLAS_NUM_THREADS=1
export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
```

### 개발 40: 새 응답을 각각 한 번 생성

```bash
"$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
  vectors --dataset data/eval/reasoning_20261126/dev-v2.jsonl --arm baseline --phase dev \
  --freeze "$REASONING_REPLAY/freeze-dev.json"
"$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
  retrieve --dataset data/eval/reasoning_20261126/dev-v2.jsonl --arm baseline --phase dev \
  --freeze "$REASONING_REPLAY/freeze-dev.json"
"$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
  --credential-dir "$REASONING_CREDENTIAL_DIR" \
  generate --dataset data/eval/reasoning_20261126/dev-v2.jsonl --arm baseline --phase dev \
  --freeze "$REASONING_REPLAY/freeze-dev.json" --workers 4
"$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
  --credential-dir "$REASONING_CREDENTIAL_DIR" \
  generate --dataset data/eval/reasoning_20261126/dev-v2.jsonl --arm a --phase dev \
  --retrieval-from baseline --freeze "$REASONING_REPLAY/freeze-dev.json" --workers 4
"$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
  supplement-vectors --dataset data/eval/reasoning_20261126/dev-v2.jsonl --arm b --phase dev \
  --retrieval-from baseline --freeze "$REASONING_REPLAY/freeze-dev.json"
"$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
  retrieve --dataset data/eval/reasoning_20261126/dev-v2.jsonl --arm b --phase dev \
  --freeze "$REASONING_REPLAY/freeze-dev.json"
"$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
  --credential-dir "$REASONING_CREDENTIAL_DIR" \
  generate --dataset data/eval/reasoning_20261126/dev-v2.jsonl --arm b --phase dev \
  --freeze "$REASONING_REPLAY/freeze-dev.json" --workers 4
```

이는 기존 후보의 반복 실행이며 새 후보 선택을 수행하지 않는다. 원래 A 선택과 기준 유지 권고를 변경하지 않는다.

### 고정 20과 기존 100

고정 20은 기준과 원래 개발 선택 A만 실행한다. 고정 결과를 본 뒤 B를 실행해 대체 후보를 고르는 흐름은 없다.

```bash
for arm in baseline a; do
  "$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
    vectors --dataset data/eval/reasoning_20261126/holdout.jsonl --arm "$arm" --phase holdout \
    --freeze "$REASONING_REPLAY/freeze-final.json"
  "$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
    retrieve --dataset data/eval/reasoning_20261126/holdout.jsonl --arm "$arm" --phase holdout \
    --freeze "$REASONING_REPLAY/freeze-final.json"
  "$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
    --credential-dir "$REASONING_CREDENTIAL_DIR" \
    generate --dataset data/eval/reasoning_20261126/holdout.jsonl --arm "$arm" --phase holdout \
    --freeze "$REASONING_REPLAY/freeze-final.json" --workers 4
done

for arm in baseline a; do
  "$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
    vectors --dataset data/eval/golden_500_holdout_20261125.jsonl --arm "$arm" --phase direct100 \
    --freeze "$REASONING_REPLAY/freeze-final.json"
  "$REASONING_PYTHON" scripts/run_reasoning_golden_eval.py --work-dir "$REASONING_REPLAY" \
    retrieve --dataset data/eval/golden_500_holdout_20261125.jsonl --arm "$arm" --phase direct100 \
    --freeze "$REASONING_REPLAY/freeze-final.json"
done
```

기존 100에는 `generate` 명령을 실행하지 않는다. 결과가 없는 범위를 답변 정답률로 보고하지 않는다.

### 새 답변은 새롭게 채점

원래 병합 채점을 새 API 답변에 붙이지 않는다. 문자열이 같아 보여도 새 답변 artifact·인용 문맥·파일 SHA를 대상으로 판정한다. 동결된 채점 규칙을 유지하고, 새 blind packet과 새 채점 파일을 작성한다. 기존 리뷰 스크립트의 CLI는 원래 저장 경로가 기본이므로 새 실행에는 다음과 같이 **호출 시 WORK만 새 경로로 지정**한다. 스크립트 파일은 수정하지 않는다.

```bash
"$REASONING_PYTHON" - <<'PY'
from argparse import Namespace
from pathlib import Path
import importlib.util, os
spec = importlib.util.spec_from_file_location('new_reasoning_review', 'scripts/review_reasoning_outputs.py')
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
review.WORK = Path(os.environ['REASONING_REPLAY']).resolve()
review.packet(Namespace(dataset=Path('data/eval/reasoning_20261126/dev-v2.jsonl'),
                        phase='dev', arms=['baseline','a','b'], name='fresh-dev'))
review.packet(Namespace(dataset=Path('data/eval/reasoning_20261126/holdout.jsonl'),
                        phase='holdout', arms=['baseline','a'], name='fresh-holdout'))
PY
```

새 blind 채점과 해당 새 private map을 `merge`로 결합한 후 `review.WORK`를 새 경로로 지정한 같은 모듈의 `summarize`를 사용한다. 출력은 새 작업 아래에 둔다. 저장된 34/40·37/40·17/20·15/20을 새 실행의 점수로 대신 입력하지 않는다.

## 6. 디스크 사용과 범위

최종 기록 아카이브는 원본 내용을 손실 없이 보존한다. 큰 원본 색인·PDF·기존 재현 묶음을 새 검토용 묶음에 다시 넣지 않는다. 새 API 반복 실행도 보존 seed를 hardlink하고, 두 작은 질의 풀의 합집합만 만든다.

각 검색 작업의 runtime 인덱스는 필요한 때 실행기가 다시 구축할 수 있다. 현재 실행 프로세스가 모두 종료된 것을 확인한 뒤 **해당 새 작업의 `runtime/`만** 정리할 수 있다. 다음 명령은 새 작업 이름을 엄격히 확인한다.

```bash
"$REASONING_PYTHON" - <<'PY'
from pathlib import Path
import os, shutil
root = Path.cwd().resolve()
fresh = (root/os.environ['REASONING_REPLAY']).resolve()
assert fresh.parent == root/'artifacts' and fresh.name.startswith('reasoning-golden-replay-')
runtime = fresh/'runtime'
assert not runtime.is_symlink()
if runtime.exists():
    shutil.rmtree(runtime)
print('Removed only disposable runtime:', runtime)
PY
```

원래 run-record archiver는 원래 일곱 허용 경로만 다룬다. 새 반복 실행의 파일을 자동으로 정리하는 명령으로 전용하지 않는다. 원본·새 답변·채점·해시·비용 장부는 보존한다. 운영 설정 변경, Portal 제출, 배포, 원격 push는 이 재현 작업의 범위에 포함되지 않는다.
