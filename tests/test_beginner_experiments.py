from copy import deepcopy
import pytest
from app.experiments import plans, setup


def test_chunk_starter_changes_only_size(monkeypatch, test_cfg):
    monkeypatch.setattr(setup, 'baseline_config', lambda: test_cfg)
    a, _ = setup.selection_config('chunking', 'builtin:chunk400', 'learner')
    b, _ = setup.selection_config('chunking', 'builtin:chunk900', 'learner')
    assert a['levels'][-1]['steps'][-1]['params']['size'] == 400
    assert b['levels'][-1]['steps'][-1]['params']['size'] == 900
    comparable = deepcopy(b)
    comparable['levels'][-1]['steps'][-1]['params']['size'] = 400
    assert a == comparable
    ca, _ = plans.apply_stage(test_cfg, 'chunking', a)
    cb, _ = plans.apply_stage(test_cfg, 'chunking', b)
    assert ca.config_hash() != cb.config_hash()
    assert test_cfg.chunking.levels[-1].steps[-1].params['size'] == 200


def test_search_starter_keeps_other_search_settings(test_cfg):
    a, _ = setup.selection_config('retrieval', 'builtin:dense', 'learner')
    b, _ = setup.selection_config('retrieval', 'builtin:hybrid', 'learner')
    assert {**a, 'method': 'hybrid'} == b
    ca, _ = plans.apply_stage(test_cfg, 'retrieval', a)
    cb, _ = plans.apply_stage(test_cfg, 'retrieval', b)
    assert len(ca.retrieval[-1].retrievers) == 1
    assert len(cb.retrieval[-1].retrievers) == 2


@pytest.mark.parametrize('stage,choice', [('embed','builtin:chunk400'), ('parse','builtin:hybrid'), ('chunking','builtin:unknown')])
def test_starter_rejects_wrong_stage(stage, choice):
    with pytest.raises(ValueError):
        setup.selection_config(stage, choice, 'learner')


def test_dataset_catalog_counts_real_questions(lab_env):
    from conftest import write_dataset
    from app.api.routes.pipeline import dataset_catalog
    write_dataset(lab_env, [{'question_id':'q1', 'question':'용지 걸림', 'gold_pdf_pages':[2]}])
    assert dataset_catalog() == [{'name':'smoke', 'questions':1}]
