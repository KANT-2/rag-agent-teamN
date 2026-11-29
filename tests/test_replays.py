"""Shared assets are deduplicated; replay restores vectors without re-embedding; pins protect submissions."""
import hashlib
import json
from pathlib import Path
import pytest
from sqlalchemy import select
from tests.conftest import write_dataset


def exported(lab_env, test_cfg, root):
    from app.experiments.runner import create_experiment, run_experiment
    from app.records.export import export_experiment
    from app.replays.export import from_record
    write_dataset(lab_env, [{'question_id':'q1','question':'용지 걸림','gold_pdf_pages':[2]}], 'shared_dev')
    exp = create_experiment('캐시 실험', 'alice', test_cfg, 'shared_dev', generate=False)
    run_experiment(exp)
    m = export_experiment(exp, lab_env / 'private', code=({'commit':'a'*40, 'dirty':False}, ''))
    return from_record(lab_env / 'private' / m.record_id, root)


def test_shared_assets_are_content_addressed_and_deduplicated(lab_env, test_cfg):
    from app.replays.assets import verify, Ref
    from app.replays.export import from_record, references
    root = lab_env / 'team'
    a = exported(lab_env, test_cfg, root)
    before = {p.relative_to(root) for p in root.rglob('*') if p.is_file()}
    manifest = next((lab_env / 'private').glob('*/record.json'))
    b = from_record(manifest.parent, root)
    assert a['id'] == b['id']
    assert before == {p.relative_to(root) for p in root.rglob('*') if p.is_file()}
    assert a['path'] == f"experiment-data/replay/{a['id']}.replay.json"
    assert not (root/'records').exists()
    for ref in references(a['manifest']):
        path = verify(root, ref)
        assert path.parts[-3] == 'experiment-data'
        assert hashlib.sha256(path.read_bytes()).hexdigest() == ref['id']
    assert a['manifest']['original'] and a['manifest']['settings']['prompt']
    cfg = Ref.model_validate(a['manifest']['files']['config.yaml'])
    assert cfg.kind == 'settings' and cfg.ext == 'json'


def test_git_catalog_restores_shared_vectors_once_and_submission_pin_blocks_drop(lab_env, test_cfg, monkeypatch):
    from tests.test_records import make_team_repo, git
    from app.records import store
    from app.replays.cache import ensure, pin, cache_key
    from app.storage import vector_store, db
    from app.storage.models import ExperimentRecord, VectorCachePin
    work, remote = make_team_repo(lab_env / 'git')
    result = exported(lab_env, test_cfg, work)
    (work/'.gitattributes').write_text('experiment-data/** filter=lfs diff=lfs merge=lfs -text\n')
    git(work, 'add', '.gitattributes', 'experiment-data')
    git(work, 'commit', '-qm', 'Share replay assets')
    git(work, 'push', '-q', 'origin', 'HEAD:main')
    monkeypatch.setenv('RAG_RECORD_GIT_REMOTE',str(remote))
    sync = store.sync('alice')
    assert not sync['problems'] and result['id'] in sync['added']
    record = store.get_record(result['id'])
    assert record['manifest']['source']['replay']['chuck']['id'] == result['manifest']['chuck']['id']
    assert store.list_records(scope='experiments')['total'] == 1
    # The immutable chunks/vectors restore a new canonical cache, without any offline execution.
    import app.pipeline.offline as offline
    monkeypatch.setattr(offline, 'build_index', lambda *a,**k:pytest.fail('must not re-embed'))
    version = ensure(result['id'])
    assert version == cache_key(record)
    assert ensure(result['id']) == version
    from app.pipeline.index_store import load_index
    index = load_index(version)
    assert index.units and index.vectors().shape[1] == 64
    hits, _ = vector_store.search(version, index.vectors()[0], 2)
    assert hits
    from app.replays.cache import protected
    store.pin(result['id'], 'alice', 'checked independently')
    assert protected(version)
    store.unpin(result['id'], 'alice')
    assert not protected(version)
    pin(version, 'submission', 'submitted-once')
    assert db.scalar(select(VectorCachePin.reference_id)) == 'submitted-once'
    from app.errors import Conflict
    with pytest.raises(Conflict, match='제출'):
        vector_store.drop(version)
    # Reopening the catalog must keep the protection, rather than a process-local flag.
    db._engine.cache_clear()
    with pytest.raises(Conflict):
        vector_store.drop(version)


def test_cli_resolves_shared_question_assets_and_dataset_names(lab_env,test_cfg,monkeypatch):
    from app.replays.assets import Ref
    from app.records.cli import dataset_path
    from app import config
    root=lab_env/'team'
    result=exported(lab_env,test_cfg,root)
    question=result['manifest']['question']
    monkeypatch.setattr(config,'ROOT',root)
    (lab_env/'data/eval/shared_dev.jsonl').unlink()
    expected=root/Ref.model_validate(question).path
    assert dataset_path(question['id']) == expected
    assert dataset_path('shared_dev') == expected
    assert 'q1' in expected.read_text()


def test_lexical_replay_restores_bm25_without_a_vector_collection(lab_env, test_cfg):
    from app.config import Step
    from app.pipeline.index_store import load_index
    from app.replays.cache import ensure
    from app.replays.store import ingest_local
    from app.storage import vector_store

    cfg = test_cfg.model_copy(deep=True)
    cfg.indexes[0].embedder = None
    cfg.retrieval[0].retrievers = [Step(op="bm25", params={"index": cfg.indexes[0].name})]
    cfg.post = []
    root = lab_env / "sparse"
    replay = exported(lab_env, cfg, root)
    ingest_local(root, replay["id"], "alice")
    version = ensure(replay["id"])
    assert load_index(version).units
    with vector_store.client_for(version) as client:
        assert not client.collection_exists(vector_store.collection_name(version))


def test_remote_query_warmup_avoids_a_billed_synthetic_request(test_cfg, monkeypatch):
    from types import SimpleNamespace
    from app.config import Step
    from app.experiments.runner import _warmup
    from app.pipeline import index_store

    cfg = test_cfg.model_copy(deep=True)
    name = cfg.indexes[0].name
    cfg.retrieval[0].retrievers = [Step(op="dense", params={"index": name})]
    cfg.post = []
    remote = Step(op="openai", params={"model": "text-embedding-3-small"})
    monkeypatch.setattr(index_store, "load_index",
                        lambda _: SimpleNamespace(indexes={name: SimpleNamespace(embedder=remote)}))
    _warmup(cfg, "cached-remote-index")
