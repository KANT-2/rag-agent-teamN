"""Execute a replay against its shared vector cache using the existing lab runner."""
from pathlib import Path
from app.config import PipelineConfig
from app.records import store
from app.replays.cache import ensure, pin
from app.replays.store import graph
from app.storage import db
from app.storage.models import VectorCachePin
from sqlalchemy import delete


def run(record_id: str, owner: str, directory: Path, key, progress):
    from app.experiments.runner import create_experiment, run_experiment
    from app.records.export import export_experiment
    from app.submission.selection import code_issue
    from app.config import git_commit_sha
    record = store.get_record(record_id)
    issue = code_issue(record, git_commit_sha())
    if issue:
        raise ValueError(issue['message'])
    cfg = PipelineConfig.from_yaml_str(store.config_text(record_id))
    version = ensure(record_id, owner, progress)
    pin(version, 'execution', directory.name)
    try:
        m = record['manifest']
        exp = create_experiment('재현: ' + record['title'][:190], owner, cfg, record['dataset_name'],
            hypothesis=m.get('hypothesis', ''), repeats=m.get('repeats', 1), generate=m.get('generate', True),
            dataset_path=store.file_path(record_id, 'dataset.jsonl'), extra_notes={'prebuilt_replay':record_id})
        run_experiment(exp, progress, openai_api_key=key)
        # The intermediate export is private and never committed. Its files become shared assets.
        result = export_experiment(exp, directory / 'private', author=owner,
            code=({'commit':git_commit_sha(), 'dirty':False}, ''), dataset_file=store.file_path(record_id, 'dataset.jsonl'))
        return directory / 'private' / result.record_id
    finally:
        db.execute(delete(VectorCachePin).where(VectorCachePin.index_version == version,
            VectorCachePin.kind == 'execution', VectorCachePin.reference_id == directory.name))
