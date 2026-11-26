"""Small additive SQLite upgrades, run under the same schema lock as create_all."""
from sqlalchemy import inspect


def migrate(engine):
    columns={column['name'] for column in inspect(engine).get_columns('lab_runs')}
    if 'purpose' not in columns:
        with engine.begin() as connection:
            connection.exec_driver_sql('ALTER TABLE lab_runs ADD COLUMN purpose TEXT NULL')
    jobs = {column['name'] for column in inspect(engine).get_columns('jobs')}
    with engine.begin() as connection:
        if 'retry_count' not in jobs:
            connection.exec_driver_sql('ALTER TABLE jobs ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0')
        if 'execution' not in jobs:
            connection.exec_driver_sql("ALTER TABLE jobs ADD COLUMN execution JSON NOT NULL DEFAULT '{}'")
