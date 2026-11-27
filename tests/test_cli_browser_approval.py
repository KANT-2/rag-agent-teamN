"""The browser approves an expiring one-time connection, without exposing exchange secrets in URLs."""
import secrets

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.api.auth import SESSION_USER
from app.api.cli_sessions import BrowserConnections

ORIGIN='https://lab.example.test'


@pytest.fixture
def server(lab_env,set_env):
    from app.api.main import create_app
    set_env(GOOGLE_OAUTH_ENABLED='1',GOOGLE_OAUTH_CLIENT_ID='testing',GOOGLE_OAUTH_CLIENT_SECRET='testing',
        GOOGLE_OAUTH_SESSION_SECRET='s'*48,GOOGLE_OAUTH_ALLOWED_EMAILS='member@example.test',
        GOOGLE_OAUTH_REDIRECT_URI=ORIGIN+'/api/auth/google/callback')
    app=create_app(serve_web=False)
    @app.get('/test/login')
    def login(request: Request):
        request.session[SESSION_USER]={'sub':'google-subject','email':'member@example.test','email_verified':True}
    with TestClient(app,base_url=ORIGIN) as client:
        yield app,client


def test_only_same_origin_browser_approval_unlocks_one_time_exchange(server):
    app,client=server
    assert client.post('/api/auth/cli/start').status_code==403
    started=client.post('/api/auth/cli/start',headers={'Origin':ORIGIN})
    assert started.status_code==200 and started.headers['cache-control']=='no-store'
    pending=started.json();secret=pending['device_secret'];url=pending['verification_url']
    assert secret not in url and secret!=pending['user_code']
    assert client.get(url).status_code==200
    assert 'Google로 로그인' in client.get(url).text
    assert client.post('/api/auth/cli/poll',json={'device_secret':secret},headers={'Origin':ORIGIN}).json()=={'status':'pending'}
    fields={'code':pending['user_code'],'decision':'approve'}
    assert client.post('/api/auth/cli/approve',data=fields,headers={'Origin':ORIGIN}).status_code==401
    client.get('/test/login')
    cookie=client.cookies.get('__Host-rag_google_session')
    approval=client.get(url)
    assert secret not in approval.text and cookie not in approval.text
    assert 'member@example.test' in approval.text
    assert client.post('/api/auth/cli/approve',data=fields,headers={'Origin':'https://evil.example'}).status_code==403
    assert client.post('/api/auth/cli/approve',data=fields).status_code==403
    approval_result=client.post('/api/auth/cli/approve',data=fields,headers={'Origin':ORIGIN})
    assert approval_result.status_code==200
    cookie=approval_result.request.headers['cookie'].split('__Host-rag_google_session=',1)[1].split(';',1)[0]
    # Only the CLI holding the unguessable exchange secret receives the original session.
    assert client.post('/api/auth/cli/poll',json={'device_secret':secrets.token_urlsafe(32)},headers={'Origin':ORIGIN}).status_code==404
    client.cookies.clear()
    result=client.post('/api/auth/cli/poll',json={'device_secret':secret},headers={'Origin':ORIGIN})
    assert result.headers['cache-control']=='no-store' and result.headers['referrer-policy']=='no-referrer'
    data=result.json();assert data['cookie_value']==cookie and data['owner']=='member@example.test'
    assert client.post('/api/auth/cli/poll',json={'device_secret':secret},headers={'Origin':ORIGIN}).status_code==404
    assert not app.state.cli_connections.pending


def test_pending_connections_expire_on_time_and_process_restart_and_are_bounded():
    now=[0.]
    service=BrowserConnections(clock=lambda:now[0])
    pending=service.start()
    restarted=BrowserConnections(clock=lambda:now[0])
    from fastapi import HTTPException
    with pytest.raises(HTTPException):restarted.poll(pending['device_secret'])
    now[0]=301
    with pytest.raises(HTTPException):service.poll(pending['device_secret'])
    assert not service.pending
    for _ in range(100):service.start()
    with pytest.raises(HTTPException) as error:service.start()
    assert error.value.status_code==429


def test_cancel_and_invalid_poll_never_return_or_echo_a_session(server):
    app,client=server
    p=client.post('/api/auth/cli/start',headers={'Origin':ORIGIN}).json()
    client.get('/test/login')
    assert client.post('/api/auth/cli/approve',data={'code':p['user_code'],'decision':'cancel'},headers={'Origin':ORIGIN}).status_code==200
    assert client.post('/api/auth/cli/poll',json={'device_secret':p['device_secret']},headers={'Origin':ORIGIN}).status_code==404
    invalid='secret-not-for-error-output'
    response=client.post('/api/auth/cli/poll',json={'device_secret':invalid},headers={'Origin':ORIGIN})
    assert response.status_code==422 and invalid not in response.text
