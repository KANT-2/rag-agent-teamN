import pytest
from sqlalchemy.exc import NoResultFound
from app.learning.journey import journey,setting_diff
from app.storage import db
from app.storage.models import LabRun


def save(key,stage,counts,parents=(),documents=()):
    db.add(LabRun(record_id=key,stage=stage,owner='alice',label='manual',created_at='2026-11-25',
                  inputs={'scope':'version','settings':{},'parents':list(parents),**counts},payload={'documents':[{'source_file':name} for name in documents]}))


def test_journey_aggregates_actual_parent_pages_and_checks_permissions(lab_env):
    save('p1','pdf',{'page_count':2},documents=['first.pdf'])
    save('p2','pdf',{'page_count':3},documents=['second.pdf'])
    parents=[{'stage':'pdf','kind':'version','record_id':key} for key in ['p1','p2']]
    save('c','chunking',{'chunk_count':12},parents)
    save('e','embedding',{'vector_count':12,'dimension':16},[{'stage':'chunking','kind':'version','record_id':'c'}])
    value=journey('embedding','version','e','alice')
    assert value['counts']=={'pages':5,'chunks':12,'vectors':12,'dimension':16,'docs':2}
    assert set(value['documents'])=={'first.pdf','second.pdf'}
    assert len(value['lineage'])==4
    assert journey('embedding','version','e','bob') == value
    with pytest.raises(NoResultFound):journey('embedding','version','missing','bob')


def test_setting_diff_reports_changed_values_without_unchanged_fields():
    assert setting_diff({'size':600,'overlap':80},{'size':900,'overlap':80})==[{'path':'size','key':'size','a':600,'b':900}]
