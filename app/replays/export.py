"""Convert an execution export into shared assets. Also used by the non-destructive migration."""
from __future__ import annotations
import json
from pathlib import Path
import yaml
from app.replays.assets import encode, json_asset, put, Ref

# These are runtime adapter names; the repository contains only the seven shared directories.
def kind_for(name: str) -> str:
    if name.startswith('inputs/') or name == 'index/docs.jsonl':
        return 'parse'
    if name in ('index/chunks.jsonl', 'index/repr.jsonl'):
        return 'chuck'
    if name in ('index/vectors.npy', 'index/vector_manifest.jsonl'):
        return 'vector'
    if name == 'dataset.jsonl':
        return 'question'
    if name.startswith('index/') and name != 'index/build_trace.jsonl' or name in ('config.yaml', 'config.json', 'code.diff'):
        return 'settings'
    return 'replay'


def from_record(directory: Path, root: Path, *, pdfs: dict[str, Path] | None = None,
                parent: str | None = None) -> dict:
    old = json.loads((directory / 'record.json').read_text())
    files, settings, originals = {}, {}, []
    for name, entry in sorted(old['files'].items()):
        source = directory / name
        if name == 'config.yaml':
            config = yaml.safe_load(source.read_text()) or {}
            files[name] = json_asset(root, 'settings', config)
            for stage, value in config.items():
                if stage in ('name', 'cache'):
                    continue
                settings[stage] = json_asset(root, 'settings', value)
        else:
            files[name] = put(root, kind_for(name), source=source, ext=source.suffix[1:], rows=entry.get('rows'))
    from app.pipeline.offline import find_pdf
    for doc in old.get('documents', []):
        path = (pdfs or {}).get(doc['file']) or find_pdf(doc['file'])
        if path and path.is_file():
            ref = put(root, 'original', source=path, ext='pdf')
            if doc.get('sha256') and doc['sha256'] != ref['id']:
                raise ValueError(f"원본 PDF 해시 불일치: {doc['file']}")
            originals.append({'name': doc['file'], 'asset': ref})
    # Metadata has no embedded document text, chunks or vectors.
    metadata = {k: v for k, v in old.items() if k not in ('record_id', 'agent', 'files', 'reproduce', 'schema', 'parent')}
    replay = {'schema': 'brother-lab/replay@1', 'metadata': metadata, 'parent': parent,
              'original': originals, 'parse': files.get('index/docs.jsonl'),
              'chuck': files.get('index/chunks.jsonl'), 'vector': files.get('index/vectors.npy'),
              'settings': settings, 'question': files.get('dataset.jsonl'), 'files': files}
    # Manual parse output keeps its original structured blocks, not the post-chunking text stream.
    content_ref = ((locals().get('config') or {}).get('parse', {}).get('params') or {}).get('content_ref')
    if content_ref:
        replay['parsed_pages'] = files.get(f"inputs/{content_ref['sha256']}.json")
    ref = json_asset(root, 'replay', replay)
    source = root / Ref.model_validate(ref).path
    target = source.with_name(ref['id'] + '.replay.json')
    if not target.exists():
        source.rename(target)
    elif source.exists():
        source.unlink()
    return {'id': ref['id'], 'path': 'experiment-data/replay/' + ref['id'] + '.replay.json', 'manifest': replay}


def references(replay: dict) -> list[dict]:
    refs = {}
    def visit(value):
        if isinstance(value, dict):
            if all(k in value for k in ('kind', 'id', 'ext', 'bytes')):
                ref = Ref.model_validate(value)
                refs[ref.path] = ref.dump()
            else:
                for child in value.values():
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(replay)
    return list(refs.values())
