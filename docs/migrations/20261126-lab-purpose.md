# 실험 목적 메타데이터

`lab_runs.purpose TEXT NULL`을 추가해요. 기존 결과는 NULL 그대로 보존해요. 문서 읽기·조각 나누기·검색용 변환·찾아보기 생성 요청의 선택 항목이고, 결과를 만드는 설정 해시나 벡터 계산에는 쓰지 않아요. 같은 값은 기존 `inputs.purpose`에도 남겨요.

`db.get_engine()`이 처음 연결할 때 기존 `portalocker` 스키마 잠금 안에서 `create_all()` 다음에 컬럼 유무를 확인해요. 컬럼이 없으면 다음 SQL을 한 번 실행해요.

```sql
ALTER TABLE lab_runs ADD COLUMN purpose TEXT NULL;
```

API와 워커가 동시에 열어도 같은 잠금을 써요. 새 DB는 모델 정의로 컬럼을 만들고, 이미 추가된 DB는 다시 ALTER하지 않아요. 별도 패키지나 수동 재생성은 필요하지 않아요. 기존 DB가 읽기 전용이면 앱의 기존 SQLite 쓰기 작업과 마찬가지로 쓰기 권한이 필요해요.

`tests/test_version_purpose.py`에서 이전 컬럼만 가진 임시 SQLite에 기존 행을 넣고 업그레이드·재실행·데이터 보존을 검사해요. 운영 DB에는 이 라운드에서 접근하지 않았어요. 실험 가설·판단·부모 연결은 이미 있던 Experiment/ExperimentNote 필드와 revision 검사를 재사용해요.
