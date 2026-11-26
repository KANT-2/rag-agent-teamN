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
