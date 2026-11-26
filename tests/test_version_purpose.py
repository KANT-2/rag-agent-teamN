import sqlite3
from sqlalchemy import inspect,select
from app.storage import db
from app.storage.models import LabRun
from app.storage.migrations import migrate
from app.experiments import data_versions as versions
from app.config import Step


def test_old_lab_runs_schema_is_upgraded_without_losing_records(tmp_path):
    path=tmp_path/'legacy.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE lab_runs(record_id TEXT PRIMARY KEY,stage TEXT NOT NULL,owner TEXT NOT NULL,label TEXT NOT NULL,created_at TEXT NOT NULL,inputs JSON NOT NULL,payload JSON NOT NULL)')
        connection.execute("INSERT INTO lab_runs VALUES('old','pdf','alice','manual','2026-01-01','{}','{}')")
    engine=db.get_engine(path)
    migrate(engine)
    assert 'purpose' in {column['name'] for column in inspect(engine).get_columns('lab_runs')}
    with engine.connect() as connection:
        assert connection.execute(select(LabRun.record_id,LabRun.purpose)).one()==('old',None)


def test_purpose_survives_each_preparation_stage(lab_env,test_cfg):
    parsed=versions.create_parse(versions.ParseVersion(filename='sample_manual.pdf',parse=test_cfg.parse,purpose='표를 읽는지 확인해요'),'alice')
    chunks=versions.create_chunk(versions.ChunkVersion(source=parsed,chunking=test_cfg.chunking,purpose='문맥을 함께 찾을까요'),'alice')
    embedded=versions.create_embedding(versions.EmbedVersion(source=chunks,embed=Step(op='hash',params={'dim':16}),purpose='검색할 조각을 만들어요'),'alice',None)
    rows=db.rows(select(LabRun.record_id,LabRun.purpose).where(LabRun.owner=='alice'))
    assert {row['purpose'] for row in rows}=={'표를 읽는지 확인해요','문맥을 함께 찾을까요','검색할 조각을 만들어요'}
    assert embedded['record_id'] in {row['record_id'] for row in rows}
