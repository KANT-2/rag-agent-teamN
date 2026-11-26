def test_work_settings_become_experiment_a_without_cloning(lab_env,test_cfg,monkeypatch):
    from app.experiments.workbench import records
    from app.experiments import plans
    from app.pipeline import stages
    from app.storage import db
    from app.storage.models import RagWork
    work=records.create(records.WorkRequest(source_file='sample_manual.pdf'), 'alice')
    from sqlalchemy import update
    configs={row['key']:row['config'] for row in stages.templates(test_cfg)}
    db.execute(update(RagWork).where(RagWork.work_id==work['work_id']).values(state={'source_files':['sample_manual.pdf'],'base':test_cfg.model_dump(),'configs':configs,'outputs':{}}))
    plan=plans.Plan(base_work=work['work_id'],questions=['토너 교체'])
    arm,_=plans._base(plan,'bob','unused')
    assert arm.cfg.parse==test_cfg.parse and arm.cfg.chunking==test_cfg.chunking
    assert len(records.list_work('bob'))==1


def test_existing_work_comparisons_remain_team_readable(lab_env):
    from app.experiments.workbench import records
    work=records.create(records.WorkRequest(source_file='sample_manual.pdf'),'alice')
    from sqlalchemy import update
    from app.storage import db
    from app.storage.models import RagWork
    db.execute(update(RagWork).where(RagWork.work_id==work['work_id']).values(comparison={'work_id':'baseline','name':'비교 전'}))
    pair,=records.legacy_comparisons('bob')
    assert pair['baseline_id']=='baseline' and pair['work_id']==work['work_id']


def test_team_reuse_creates_own_work_without_creating_an_ab_record(lab_env):
    from app.experiments.workbench import records
    original=records.create(records.WorkRequest(source_file='sample_manual.pdf'),'alice')
    copied=records.reuse(original['work_id'],'bob',records.ComparisonRequest(revision=0))
    assert copied['can_edit'] and copied['comparison'] is None
    assert not records.legacy_comparisons('bob')
