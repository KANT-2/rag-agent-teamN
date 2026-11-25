"""Manual vocabulary/semantic check, excluded from CI. Never opens production DBs.

Snapshot: --db /tmp/review/snapshot.sqlite3 --artifacts /tmp/review/artifacts
          --index-version idx_example --owner learner
No DB:    --pdf path/to/manual.pdf [another.pdf] [--audit-only]

PDF mode uses source pages rather than an existing index; its output is a separate
quality check, not a reproduction of a production index. Local models must already
be cached. OpenAI snapshot mode requires a cost estimate and --confirm-cost.
"""
import argparse
import json
import os
from pathlib import Path

QUERIES = ['토너', '용지 걸림', '무선 LAN', '팩스']


def show_audit(selection, unit="조각"):
    audit = selection['audit']
    print(f'입력 {audit["scanned_texts"]}{unit} 전체 → 후보 {audit["candidates"]}개 → 선택 {len(selection["terms"])}개 (도메인 우선 {audit["reserved"]}개)')
    print('용어: 전체 출현 / 이전 첫 2,000개 범위 출현 / 빈도 참고 순위 / 선택')
    for term, row in audit['domain'].items():
        print(f'  {term}: {row["count"]} / {row["first_2000_count"]} / {row["frequency_rank"]} / {"예" if row["selected"] else "아니요"}')


def show_neighbours(query, rows):
    print(f'\n{query}')
    for row in rows:
        print(f'  {row["word"]:<24} {row["grade"]} · 상대 {row["percentile"]:5.1f}% · 코사인 {row["similarity"]:.4f}')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--db', type=Path, help='복사한 검증용 DB (운영 DB 금지)')
    source.add_argument('--pdf', type=Path, nargs='+', help='DB 없이 원본 PDF로 별도 점검')
    parser.add_argument('--artifacts', type=Path)
    parser.add_argument('--index-version')
    parser.add_argument('--owner', default='learner')
    parser.add_argument('--model', default='intfloat/multilingual-e5-small', help='PDF 모드의 로컬 모델')
    parser.add_argument('--audit-only', action='store_true', help='모델 호출 없이 용어 선정만 확인')
    parser.add_argument('--word-cache', type=Path, action='append', default=[], help='기존 단어 캐시의 소모품 누락 대조')
    parser.add_argument('--confirm-cost', action='store_true')
    args = parser.parse_args()
    os.environ['RAG_SKIP_DOTENV'] = '1'
    os.environ.setdefault('HF_HUB_OFFLINE', '1')
    os.environ.setdefault('TRANSFORMERS_OFFLINE', '1')
    if args.db:
        target = args.db.resolve()
        if not target.is_file() or target.name == 'lab.sqlite3' or target.name.startswith('prod-'):
            parser.error('기존 검증용 스냅샷 DB를 지정하세요. lab.sqlite3와 prod-*는 열지 않아요.')
        if not args.artifacts or not args.index_version:
            parser.error('스냅샷에는 --artifacts와 --index-version이 필요해요.')
        os.environ.update(RAG_DB_PATH=str(target), RAG_ARTIFACT_DIR=str(args.artifacts.resolve()))
    from app.learning.embedding import index_data, vocabulary_details, neighbours, word_view
    for path in args.word_cache:
        terms = json.loads(path.read_text())['terms']
        print(f'기존 캐시 {path.name}: {len(terms)}개 · 소모품 포함 ' +
              ', '.join(f'{term}={term in terms}' for term in ['토너', '토너 카트리지', '드럼 유닛', '카트리지', '드럼']))
    if args.pdf:
        import pymupdf
        texts = []
        for path in args.pdf:
            with pymupdf.open(path) as document:
                texts.extend(page.get_text() for page in document)
        print('원본 PDF 별도 점검 (색인 재현 아님)')
        selection = vocabulary_details(texts)
        show_audit(selection,unit='쪽')
        if args.audit_only:
            return
        from app.operators.embed_ops import get_embedder
        # The registered provider uses its normal e5 passage prefix on both sides.
        model = get_embedder('sentence_transformers', {'model': args.model})
        terms = selection['terms']
        vectors = model.embed_passages(terms)
        for query in QUERIES:
            position = terms.index(query) if query in terms else None
            target = vectors[position] if position is not None else model.embed_passages([query])[0]
            rows = [{**row, 'word': terms[row['position']]} for row in neighbours(vectors, target, 8, position)]
            show_neighbours(query, rows)
    else:
        _, info, _, _ = index_data(args.index_version, args.owner)
        show_audit(vocabulary_details(info.texts))
        if args.audit_only:
            return
        for query in QUERIES:
            result = word_view(args.index_version, args.owner, query=query, confirmed=args.confirm_cost)
            if result.get('requires_confirmation'):
                print(f'비용 확인 필요: {result["estimate"]}. 확인 후 --confirm-cost로 다시 실행하세요.')
                break
            show_neighbours(query, result['neighbours'])


if __name__ == '__main__':
    main()
