from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.storage import db
from app.storage.models import EvalResult, Experiment, Job, Run
from tests.conftest import write_dataset


@pytest.fixture()
def client(lab_env, test_cfg, monkeypatch):
    from app.api.main import app
    from app.experiments import plans
    monkeypatch.setattr(plans, 'baseline_config', lambda: test_cfg)
    write_dataset(lab_env, [{'question_id':'q1','question':'용지 걸림','gold_source_file':'sample_manual.pdf','gold_pdf_pages':[2]}])
    return TestClient(app)


def test_direct_change_preserves_the_selected_baseline_and_rejects_a_changed_source(client, test_cfg, monkeypatch):
    from app.experiments import plans, runner
    baseline = client.post('/api/experiments/plan/base', json={}).json()
    values = {item['key']:item['config'] for item in baseline['workflow']}
    assert values['embed'] == test_cfg.indexes[-1].embedder.model_dump()
    assert values['generation'] == test_cfg.generation.model_dump()
    body = {'dataset':'smoke','base_config_hash':baseline['config_hash'],
            'change':{'stage':'dense','config':{'step':{'op':'dense','params':{'top_k':3}}}}}
    preview = client.post('/api/experiments/plan/preview', json=body)
    assert preview.is_success, preview.text
    assert preview.json()['a']['config_hash'] == baseline['config_hash']
    assert preview.json()['b']['config_hash'] != baseline['config_hash']
    created = client.post('/api/experiments/plan', json=body)
    assert created.is_success, created.text
    a, b = [runner.get_experiment(item) for item in created.json()['experiments']]
    assert a['pipeline_config_hash'] == baseline['config_hash']
    assert b['parent_experiment_id'] == a['experiment_id']
    changed = test_cfg.model_copy(deep=True)
    changed.generation.params['model'] = 'changed-mock'
    monkeypatch.setattr(plans, 'baseline_config', lambda: changed)
    assert client.post('/api/experiments/plan/preview', json=body).status_code == 409


def test_personal_key_experiments_use_the_durable_queue_without_an_api_background_run(client, test_cfg, monkeypatch):
    from app.experiments import plans, setup
    config = test_cfg.model_copy(deep=True)
    config.generation.op = 'openai'
    config.generation.params = {'model':'gpt-4.1-mini'}
    monkeypatch.setattr(plans, 'baseline_config', lambda: config)
    monkeypatch.setattr(setup, 'run_with_key', lambda *args: pytest.fail('API background execution bypassed the queue'))
    key = 'sk-personal-experiment-test'
    body = {'questions':['용지 걸림을 어떻게 해결하나요?'],'generate':True}
    assert client.post('/api/experiments/plan/preview', json=body).json()['requires_openai'] is True
    assert client.post('/api/experiments/plan', json=body).status_code == 422
    response = client.post('/api/experiments/plan', headers={'X-OpenAI-API-Key':key}, json=body)
    assert response.is_success, response.text
    result = response.json()
    assert result['browser_key'] is False and len(result['job_ids']) == 1
    from sqlalchemy import select
    job = db.row(select(Job).where(Job.job_id == result['job_ids'][0]))
    assert job['status'] == 'queued' and job['credential'] and key not in job['credential']
    assert key not in response.text


def test_paired_results_are_paged_without_answer_bodies_and_align_repeated_questions(client, test_cfg):
    from app.experiments import runner
    from sqlalchemy import select
    ids = [runner.create_experiment(label,'local',test_cfg,'smoke',generate=True,repeats=2) for label in ('A','B')]
    for arm, exp_id in enumerate(ids):
        attempt = f'attempt-{arm}'
        db.execute(update(Experiment).where(Experiment.experiment_id == exp_id).values(status='done',active_attempt=attempt))
        for repeat in range(2):
            for number in range(25):
                if arm == 1 and repeat == 0 and number == 3:
                    continue
                run_id = f'run-{arm}-{repeat}-{number}'
                row = {'run_id':run_id,'trace_id':f'trace-{run_id}','question_id':f'q{number}',
                       'question':f'질문 {number}','repeat':repeat,'has_gold':True,
                       'answer':'긴 답변 ' * 2000,'retrieved':[{'rank':1,'source_file':'sample_manual.pdf','pdf_pages':[2]}],
                       'first_gold_rank':5 if arm == 0 else 1,'answer_correct':None,'error':None,'latency_ms':10}
                db.add(Run(run_id=run_id,experiment_id=exp_id,experiment_attempt=attempt,trace_id=row['trace_id'],
                           question_id=row['question_id'],question=row['question'],created_at=f'2026-11-26T00:{repeat:02}:{number:02}',status='ok'))
                db.add(EvalResult(run_id=run_id,experiment_id=exp_id,question_id=row['question_id'],result=row))
    url = f'/api/experiments/{ids[0]}/results'
    query = {'comparison':ids[1],'limit':7}
    first = client.get(url, params=query)
    assert first.is_success, first.text
    page = first.json()
    assert page['total'] == 50 and len(page['rows']) == 7
    assert all('answer' not in (row['a'] or {}) and 'retrieved' not in (row['a'] or {}) for row in page['rows'])
    assert len(first.content) < 15000
    assert len({row['key'] for row in page['rows']}) == 7
    missing = next(row for row in page['rows'] if row['question_id'] == 'q3')
    assert missing['a'] and missing['b'] is None
    second = client.get(url, params={**query,'offset':7}).json()
    assert page['attempt_id'] == second['attempt_id']
    assert not ({row['key'] for row in page['rows']} & {row['key'] for row in second['rows']})
    improved = client.get(url, params={**query,'view':'improved'}).json()
    assert improved['total'] == 49
    run_id = page['rows'][0]['a']['run_id']
    detail = client.get(f'/api/experiments/{ids[0]}/results/{run_id}')
    assert detail.is_success and len(detail.json()['answer']) > 1000
    assert client.get(f'/api/experiments/{ids[1]}/results/{run_id}').status_code == 404
    metadata = client.get(f'/api/experiments/{ids[0]}?include_results=false').json()
    assert metadata['results'] == []
    assert 'config_yaml' not in metadata['experiment']
    assert metadata['experiment']['notes']['generate'] is True
    assert client.get(url, params={'limit':101}).status_code == 422
    # Equal IDs from different datasets must not pair different question text.
    changed_id = page['rows'][0]['b']['run_id']
    saved = db.scalar(select(EvalResult.result).where(EvalResult.run_id == changed_id))
    db.execute(update(EvalResult).where(EvalResult.run_id == changed_id).values(result={**saved,'question':'다른 질문'}))
    assert client.get(url, params=query).json()['total'] == 51
