"""Manual semantic-quality check against a disposable DB snapshot; excluded from CI.

Example (run from the repository root):
  PYTHONPATH=. .venv/bin/python scripts/inspect_embedding_words.py \
    --db /tmp/review/snapshot.sqlite3 --artifacts /tmp/review/artifacts \
    --index-version idx_example --owner learner

For OpenAI, inspect the estimate first, then repeat with --confirm-cost.
The DB and artifacts must refer to the same copied snapshot. No model is downloaded
by this script; use an already available local model or the existing provider.
"""
import argparse
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, required=True, help='복사한 검증용 DB (운영 DB 금지)')
    parser.add_argument('--artifacts', type=Path, required=True, help='같은 스냅샷의 산출물 폴더; 학습 캐시가 여기에 저장돼요')
    parser.add_argument('--index-version', required=True)
    parser.add_argument('--owner', required=True)
    parser.add_argument('--confirm-cost', action='store_true', help='표시된 비용을 확인한 뒤에만 사용하세요')
    args = parser.parse_args()
    target = args.db.resolve()
    if not target.is_file() or target.name == 'lab.sqlite3' or target.name.startswith('prod-'):
        parser.error('기존 검증용 스냅샷 DB를 지정하세요. lab.sqlite3와 prod-*는 열지 않아요.')
    os.environ.update(RAG_SKIP_DOTENV='1', RAG_DB_PATH=str(target), RAG_ARTIFACT_DIR=str(args.artifacts.resolve()))
    os.environ.setdefault('HF_HUB_OFFLINE','1')
    os.environ.setdefault('TRANSFORMERS_OFFLINE','1')
    from app.learning.embedding import word_view
    for query in ['토너', '용지 걸림', '무선 LAN', '팩스']:
        result = word_view(args.index_version, args.owner, query=query, confirmed=args.confirm_cost)
        print(f'\n{query} · 실제 문서 용어 {result["count"]}개')
        if result.get('requires_confirmation'):
            print(f'비용 확인 필요: {result["estimate"]}. 확인 후 --confirm-cost로 다시 실행하세요.')
            break
        for row in result['neighbours']:
            print(f'  {row["word"]:<24} {row["grade"]} · 상대 {row["percentile"]:5.1f}% · 코사인 {row["similarity"]:.4f}')


if __name__ == '__main__':
    main()
