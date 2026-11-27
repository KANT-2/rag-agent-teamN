"""Retired personal lab keys never authenticate; browser and submission credentials remain distinct."""
import dataclasses

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from app.accounts import AccountPolicy
from app.api.auth import SESSION_USER, GoogleAuth, configure_google, current_owner
from app.api.deps import browser_access
from app.storage import db

ORIGIN = 'https://lab.example.test'
MEMBER = 'member@example.test'
RETIRED = {'Authorization': 'Bearer rlab_retired-personal-key'}


@pytest.fixture
def lab(lab_env):
    app = FastAPI()
    configure_google(app, GoogleAuth('client-id', 'client-secret', 's'*48,
        ORIGIN+'/api/auth/google/callback', ORIGIN, AccountPolicy(True, frozenset({MEMBER}), frozenset())))
    @app.get('/test/login')
    def login(request: Request):
        request.session[SESSION_USER] = {'sub':'google-account','email':MEMBER,'email_verified':True}
    @app.api_route('/api/whoami', methods=['GET','POST'], dependencies=[Depends(browser_access)])
    def whoami(request: Request):
        return {'owner':current_owner(request)}
    with TestClient(app, base_url=ORIGIN) as client:
        yield app, client


def test_retired_keys_never_replace_browser_login_or_authorize_writes(lab):
    app, client = lab
    assert client.get('/api/whoami').status_code == 401
    assert client.get('/api/whoami',headers=RETIRED).status_code == 401
    assert client.post('/api/whoami',headers=RETIRED).status_code == 401
    client.get('/test/login')
    assert client.get('/api/whoami').json() == {'owner':MEMBER}
    assert client.get('/api/whoami',headers=RETIRED).status_code == 401
    assert client.post('/api/whoami').status_code == 403
    assert client.post('/api/whoami',headers={'Origin':'https://elsewhere.example'}).status_code == 403
    assert client.post('/api/whoami',headers={'Origin':ORIGIN}).json() == {'owner':MEMBER}
    # An unrelated reverse-proxy Bearer value does not supplant the Google session.
    assert client.get('/api/whoami',headers={'Authorization':'Bearer proxy-value'}).json() == {'owner':MEMBER}
    app.state.google_auth = dataclasses.replace(app.state.google_auth,
        policy=AccountPolicy(True,frozenset({'other@example.test'}),frozenset()))
    assert client.get('/api/whoami').status_code == 401


def test_personal_key_routes_are_removed_and_local_mode_rejects_old_keys(lab_env, set_env):
    from app.api.main import create_app
    set_env(GOOGLE_OAUTH_ENABLED='0')
    with TestClient(create_app(serve_web=False)) as client:
        for method in ('GET','POST','DELETE'):
            assert client.request(method,'/api/api-key').status_code == 404
        for path in ('/api/records','/api/replays','/api/jobs','/api/submissions/runner-bearer'):
            assert client.get(path,headers=RETIRED).status_code == 401
        assert client.post('/api/records/sync',headers=RETIRED).status_code == 401
        assert client.post('/api/replays/run',headers=RETIRED,json={}).status_code == 401
        assert client.get('/api/jobs').status_code == 200
        assert '/api/api-key' not in client.get('/openapi.json').json()['paths']


def test_migration_drops_legacy_hashes_and_preserves_submission_and_personal_openai(lab_env):
    from app.storage.models import Base, RunnerAuth, PersonalOpenAIKey
    from app.storage.migrations import migrate
    from app.storage import personal_openai, credentials
    engine = db.get_engine()
    assert 'api_keys' not in Base.metadata.tables
    db.add(RunnerAuth(id=1,token_digest='runner-kept',issued_at='2026-11-27T00:00:00Z'))
    db.add(PersonalOpenAIKey(subject='subject',credential=credentials.seal('subject\0sk-private-openai-kept')))
    with engine.begin() as connection:
        connection.exec_driver_sql('CREATE TABLE api_keys (owner TEXT PRIMARY KEY,digest TEXT NOT NULL)')
        connection.exec_driver_sql("INSERT INTO api_keys VALUES ('old-owner','retired-hash')")
    migrate(engine)
    migrate(engine)
    assert 'api_keys' not in inspect(engine).get_table_names()
    assert db.scalar(select(RunnerAuth.token_digest)) == 'runner-kept'
    assert personal_openai.read('subject') == 'sk-private-openai-kept'
