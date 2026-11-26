from sqlalchemy import update
from app.experiments import runner
from app.learning.experiments import history
from app.storage import db
from app.storage.models import Experiment


def test_history_keeps_question_sets_separate_and_never_scores_errors(lab_env,test_cfg):
    a=runner.create_experiment('처음','alice',test_cfg,'직접 입력',questions=['토너'])
    b=runner.create_experiment('다시','alice',test_cfg,'직접 입력',questions=['토너'],parent_experiment_id=a)
    runner.create_experiment('다른 질문','alice',test_cfg,'직접 입력',questions=['용지'])
    db.execute(update(Experiment).where(Experiment.experiment_id==a).values(status='done',summary={'n_questions':10,'hit@5':.8}))
    db.execute(update(Experiment).where(Experiment.experiment_id==b).values(status='done',summary={'n_questions':10,'n_errors':1,'hit@5':1}))
    data=history(a)
    assert {row['experiment_id'] for row in data['records']}=={a,b}
    assert data['best']==a
    assert next(row for row in data['records'] if row['experiment_id']==b)['hit5'] is None


def test_quality_improvement_reports_tokens_cost_and_requires_judgement():
    from app.learning.experiments import interpretation
    base={'status':'done','dataset_name':'q','dataset_version':'v','notes':{},'summary':{'n_retrieval_scored':100,'hit@5':.8,'input_tokens_avg':100,'output_tokens_avg':0,'cost_avg_usd':.001,'latency_avg_ms':100}}
    current={**base,'summary':{**base['summary'],'hit@5':.85,'input_tokens_avg':210,'cost_avg_usd':.0022}}
    result=interpretation(current,base)
    assert result['delta']==5 and result['token_ratio']==2.1 and result['state']=='decide'
    assert abs(result['cost_per_100_delta']-.12)<.000001
    assert interpretation({**current,'summary':{**current['summary'],'hit@5':.7}},base)['state']=='revert'
    assert interpretation({**current,'summary':{**current['summary'],'n_errors':1}},base)['state']=='unknown'
    assert interpretation({**current,'dataset_version':'other'},base)['state']=='unknown'


def test_loss_aggregation_links_questions_to_the_first_missing_stage(lab_env,test_cfg,monkeypatch):
    from app.learning.experiments import insights
    from app.learning import traces
    experiment=runner.create_experiment('근거 확인','alice',test_cfg,'직접 입력',questions=['q'])
    monkeypatch.setattr(runner,'experiment_results',lambda _: [{'trace_id':'t1'},{'trace_id':'t2'},{'trace_id':'t3'}])
    monkeypatch.setattr(traces,'view',lambda trace,owner:{'question':trace,'gold':[{'pdf_page':2}], 'diagnosis':{'first_failure':'mmr' if trace!='t3' else 'context','option':'rerank'}})
    result=insights(experiment,'alice')
    assert result['losses'][0]['stage']=='mmr' and result['losses'][0]['count']==2
    assert result['losses'][0]['questions'][0]['trace_id']=='t1'


def test_suggested_patch_changes_one_option_and_rejects_extra_fields(test_cfg):
    import pytest
    from pydantic import ValidationError
    from app.experiments.plans import Arm,Change,_variant
    search=test_cfg.retrieval[-1]
    candidate=next(item for item in search.retrievers if item.op in {'dense','bm25'})
    variant=_variant(Arm(test_cfg),Change(stage=candidate.op,patch={'top_k':50}),'alice')
    selected=next(item for item in variant.cfg.retrieval[-1].retrievers if item.op==candidate.op)
    assert selected.params['top_k']==50
    assert variant.cfg.parse==test_cfg.parse and variant.cfg.chunking==test_cfg.chunking
    with pytest.raises(ValidationError):Change(stage='dense',patch={'top_k':50,'temperature':1})
    with pytest.raises(ValueError):_variant(Arm(test_cfg),Change(stage='dense',patch={'top_k':501}),'alice')
    with pytest.raises(ValueError):_variant(Arm(test_cfg),Change(stage='parse',patch={'top_k':30}),'alice')


def test_missing_token_records_are_unknown_not_zero():
    from app.learning.experiments import interpretation
    base={'status':'done','dataset_name':'q','dataset_version':'v','notes':{},'summary':{'n_questions':10,'hit@5':.5,'input_tokens_avg':10,'output_tokens_avg':5}}
    current={**base,'summary':{'n_questions':10,'hit@5':.6,'input_tokens_avg':None,'output_tokens_avg':None}}
    result=interpretation(current,base)
    assert result['token_ratio'] is None and result['state']=='decide'
    assert '기록이 없어' in result['tradeoffs'][0]
    no_price=interpretation({**current,'summary':{**base['summary'],'hit@5':.6}},base)
    assert no_price['token_ratio']==1 and no_price['state']=='decide'
