"""Migrate legacy record exports to shared assets without deleting or committing anything.

python -m scripts.migrate_to_replays --source records --root . --audit artifacts/replay-migration
"""
import argparse
import json
from pathlib import Path
from app.replays.export import from_record
from app.replays.assets import json_asset, Ref


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--audit', type=Path, required=True)
    args=parser.parse_args()
    source, root=args.source.resolve(), args.root.resolve()
    entries={}
    for path in sorted(source.glob('*/record.json')):
        old=json.loads(path.read_text())
        if old.get('source',{}).get('kind') == 'index_trace_evidence':continue
        entries[old['record_id']] = (path.parent, old)
    final, visiting={},set()
    def migrate(old_id):
        if old_id in final:return final[old_id]
        if old_id in visiting:raise ValueError('기준 실험 참조가 순환합니다.')
        visiting.add(old_id)
        directory, old = entries[old_id]
        parent=migrate(old['parent']) if old.get('parent') in entries else None
        result=from_record(directory,root,parent=parent)
        final[old_id]=result['id'];visiting.remove(old_id)
        print(json.dumps({'old':old_id,'replay':result['id']},ensure_ascii=False),flush=True)
        return result['id']
    for old_id in entries:migrate(old_id)
    args.audit.mkdir(parents=True,exist_ok=True)
    (args.audit/'mapping.json').write_text(json.dumps(final,indent=2))

if __name__ == '__main__':main()
