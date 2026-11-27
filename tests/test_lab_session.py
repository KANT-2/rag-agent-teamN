"""Existing browser sessions remain short-lived, host-bound, and private in the CLI."""
import json
import os
from argparse import Namespace

import httpx
import pytest


def test_client_uses_only_the_existing_session_and_same_origin(tmp_path, monkeypatch):
    from app.records.browser_session import save
    from app.records.client import LabClient, LabError
    path = save(tmp_path/'session.json','https://lab.example.test','existing.signed-session')
    monkeypatch.setenv('RAG_LAB_API_KEY','rlab_must-never-be-used')
    seen = []
    def respond(request):
        seen.append(request)
        return httpx.Response(200,json={'records':[]})
    client = LabClient('https://lab.example.test',session_file=str(path),transport=httpx.MockTransport(respond))
    client.list()
    assert seen[0].headers['cookie'] == '__Host-rag_google_session=existing.signed-session'
    assert seen[0].headers['origin'] == 'https://lab.example.test'
    assert 'authorization' not in seen[0].headers
    with pytest.raises(LabError,match='서버에만'):
        client.http.get('https://other.example.test/steal')
    assert len(seen) == 1
    assert os.stat(path).st_mode & 0o077 == 0


def test_session_file_rejects_other_hosts_shared_files_symlinks_and_header_injection(tmp_path):
    from app.records.browser_session import save, load
    path = save(tmp_path/'session.json','https://lab.example.test','signed.session')
    with pytest.raises(ValueError,match='주소'):
        load(path,'https://different.example.test')
    if os.name == 'posix':
        path.chmod(0o644)
        with pytest.raises(ValueError,match='chmod 600'):
            load(path,'https://lab.example.test')
        path.chmod(0o600)
        link = tmp_path/'link';link.symlink_to(path)
        with pytest.raises(ValueError):load(link,'https://lab.example.test')
    with pytest.raises(ValueError):
        save(path,'https://lab.example.test','cookie\r\nAuthorization:secret')


def test_cli_session_reuses_actual_google_cookie_not_a_new_bearer(lab_env, set_env, tmp_path):
    from fastapi import Request
    from fastapi.testclient import TestClient
    from app.api.auth import SESSION_USER
    from app.api.main import create_app
    from app.records.browser_session import save
    from app.records.client import LabClient
    origin='https://lab.example.test'
    set_env(GOOGLE_OAUTH_ENABLED='1',GOOGLE_OAUTH_CLIENT_ID='testing',GOOGLE_OAUTH_CLIENT_SECRET='testing',
        GOOGLE_OAUTH_SESSION_SECRET='s'*48,GOOGLE_OAUTH_ALLOWED_EMAILS='member@example.test',
        GOOGLE_OAUTH_REDIRECT_URI=origin+'/api/auth/google/callback')
    app=create_app(serve_web=False)
    @app.get('/test/login')
    def login(request: Request):
        request.session[SESSION_USER]={'sub':'google-subject','email':'member@example.test','email_verified':True}
    with TestClient(app,base_url=origin) as browser:
        browser.get('/test/login')
        path=save(tmp_path/'session.json',origin,browser.cookies.get('__Host-rag_google_session'))
        browser.cookies.clear()
        def request(req):
            response=browser.request(req.method,req.url.path,headers=dict(req.headers),content=req.content)
            return httpx.Response(response.status_code,content=response.content,headers=response.headers)
        client=LabClient(origin,session_file=str(path),transport=httpx.MockTransport(request))
        assert client.list()['total'] == 0
        assert client._call('GET','/team-members/me')['account']=='member@example.test'
        # No session creates no access, despite knowing the replay/commit ID.
        browser.cookies.clear()
        assert browser.get('/api/records').status_code == 401


def test_git_push_remains_successful_when_instant_sync_has_no_browser_session(monkeypatch,capsys,tmp_path):
    from app.records import cli, share
    from app.records.client import LabError
    monkeypatch.setenv('RAG_LAB_URL','https://lab.example.test')
    published={'record_id':'a'*64,'branch':'main','commit':'b'*40,'committed':True,'pushed':True}
    monkeypatch.setattr(share,'share',lambda *a,**k:published.copy())
    def unavailable():raise LabError('Google 로그인이 필요합니다.')
    monkeypatch.setattr(cli,'_client',unavailable)
    cli.cmd_push(Namespace(path=str(tmp_path),remote='origin',no_push=False,allow_no_lfs=False,no_sync=False))
    result=json.loads(capsys.readouterr().out)
    assert result['pushed'] and result['server']['status']=='pending'
    assert result['server']['commit']=='b'*40
