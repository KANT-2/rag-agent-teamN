"""Small SQLite upgrades and removal of retired credentials, run under the same schema lock as create_all."""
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
    submissions = {column['name'] for column in inspect(engine).get_columns('agent_submissions')}
    if 'record_id' not in submissions:
        with engine.begin() as connection:
            connection.exec_driver_sql('ALTER TABLE agent_submissions ADD COLUMN record_id TEXT NULL')
    additions = {
        'records': {
            # Earlier records were uploaded into the server's content cache.
            'source': "TEXT NOT NULL DEFAULT 'server'",
            'git_commit': 'TEXT NULL',
            'manifest_blob': 'TEXT NULL',
            'branches': 'JSON NULL',
            'shared_by': 'TEXT NULL',
            'shared_at': 'TEXT NULL',
            'shared_commit': 'TEXT NULL',
        },
        'record_files': {
            'git_blob': 'TEXT NULL',
            'lfs': 'INTEGER NOT NULL DEFAULT 0',
        },
    }
    with engine.begin() as connection:
        for table, definitions in additions.items():
            columns = {column['name'] for column in inspect(connection).get_columns(table)}
            for name, definition in definitions.items():
                if name not in columns:
                    connection.exec_driver_sql(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')

    # Personal lab Bearer keys have been retired. Their hashes and account
    # metadata must not remain usable or be recreated by ORM schema setup.
    # RunnerAuth and encrypted grading/personal OpenAI keys are separate.
    with engine.begin() as connection:
        connection.exec_driver_sql('DROP TABLE IF EXISTS api_keys')
