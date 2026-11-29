"""One-time browser approval for reusing an existing Google session in the CLI.

Pending transfers live in the application instance for at most five minutes and
are lost on restart. No API key, permanent credential, or new session is minted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from html import escape
import secrets
import re
from threading import Lock
import time
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from app.api.auth import google_settings, google_user, require_same_origin
from app.api.deps import browser_access
from app.api.http import read_body

_HEADERS = {'Cache-Control':'no-store', 'Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"}


@dataclass
class Pending:
    code: str
    expires: float
    result: dict | None = field(default=None,repr=False)


class BrowserConnections:
    def __init__(self, clock=time.monotonic):
        self.clock, self.lock, self.pending = clock, Lock(), {}

    def _purge(self):
        self.pending = {key:value for key,value in self.pending.items() if value.expires > self.clock()}

    def start(self) -> dict:
        with self.lock:
            self._purge()
            if len(self.pending) >= 100:
                raise HTTPException(429,'연결 요청이 많습니다. 잠시 후 다시 시도하세요.')
            secret = secrets.token_urlsafe(32)
            existing = {value.code for value in self.pending.values()}
            code = secrets.token_hex(4).upper()
            while code in existing:
                code = secrets.token_hex(4).upper()
            self.pending[hashlib.sha256(secret.encode()).hexdigest()] = Pending(code,self.clock()+300)
            return {'device_secret':secret,'user_code':code,'expires_in':300,'interval':2}

    def by_code(self, code: str) -> Pending:
        self._purge()
        value = next((p for p in self.pending.values() if p.code==code),None)
        if value is None:
            raise HTTPException(404,'CLI 연결 요청이 만료되었거나 이미 처리되었습니다. CLI에서 다시 연결하세요.')
        return value

    def describe(self, code: str):
        with self.lock:
            self.by_code(code)

    def approve(self, code: str, result: dict | None):
        with self.lock:
            value = self.by_code(code)
            if value.result is not None:
                raise HTTPException(409,'이미 승인한 연결입니다.')
            if result is None:
                self.pending = {k:p for k,p in self.pending.items() if p is not value}
            else:
                value.result = result

    def poll(self, secret: str) -> dict:
        with self.lock:
            self._purge()
            key = hashlib.sha256(secret.encode()).hexdigest()
            value = self.pending.get(key)
            if value is None:
                raise HTTPException(404,'CLI 연결 요청이 만료·취소되었거나 이미 교환되었습니다.')
            if value.result is None:
                return {'status':'pending'}
            del self.pending[key]
            return {'status':'approved',**value.result}


def _page(title: str, body: str, *, status_code: int = 200) -> HTMLResponse:
    if status_code >= 400:
        body = f'<div class="error-box" role="alert">{body}</div>'
    return HTMLResponse(f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="same-origin"><title>{escape(title)} · Brother RAG Lab</title><link rel="stylesheet" href="/assets/styles.css"></head><body><main class="lab-page cli-page"><section class="panel panel-stack"><header><p class="eyebrow">Brother RAG Lab</p><h1>{escape(title)}</h1></header>{body}</section></main></body></html>''',headers={**_HEADERS,'Referrer-Policy':'same-origin'},status_code=status_code)


def configure(app) -> None:
    app.state.cli_connections = BrowserConnections()
    router = APIRouter(prefix='/api/auth/cli',include_in_schema=False)

    def connections(request):
        return request.app.state.cli_connections

    def settings(request):
        auth = google_settings(request)
        if auth is None:
            raise HTTPException(409,'이 서버는 Google 로그인을 사용하지 않아 CLI 세션 연결이 필요하지 않습니다.')
        return auth

    @router.post('/start')
    def start(request: Request):
        auth = settings(request)
        require_same_origin(request,auth)
        data = connections(request).start()
        return JSONResponse({**data,'verification_url':auth.origin+'/api/auth/cli/approve?code='+data['user_code']},headers=_HEADERS)

    @router.post('/poll')
    async def poll(request: Request):
        require_same_origin(request,settings(request))
        raw = await read_body(request,512)
        if raw is None:
            raise HTTPException(413,'CLI 연결 확인 요청이 너무 큽니다.')
        try:
            import json
            secret = json.loads(raw).get('device_secret')
        except (ValueError,AttributeError,UnicodeError):
            secret = None
        if not isinstance(secret,str) or not re.fullmatch(r'[A-Za-z0-9_-]{40,60}',secret):
            raise HTTPException(422,'CLI 연결 확인 정보를 확인하세요.')
        return JSONResponse(connections(request).poll(secret),headers=_HEADERS)

    @router.get('/approve')
    def approval_page(request: Request, code: str):
        settings(request)
        if not re.fullmatch(r'[A-F0-9]{8}',code):
            return _page('연결 코드를 확인하세요','<p>터미널에서 표시한 브라우저 연결 주소를 다시 열어 주세요.</p>',status_code=404)
        try:
            connections(request).describe(code)
        except HTTPException:
            return _page('CLI 연결 요청 만료','<p>요청이 만료되었거나 이미 처리되었습니다. 터미널에서 <code>python -m lab login</code>으로 다시 연결하세요.</p>',status_code=404)
        user = google_user(request)
        if not user:
            target='/api/auth/cli/approve?code='+code
            from urllib.parse import quote
            return _page('Google 로그인',f'<p>CLI 연결을 승인하려면 기존 Google 계정으로 로그인하세요.</p><a class="btn btn-primary" href="/api/auth/google/login?next={quote(target,safe="")}">Google로 로그인</a>')
        return _page('CLI 연결 승인',f'''<p>터미널에 표시된 연결 코드와 같은지 확인하세요.</p><p class="cli-code">{escape(code)}</p><p>로그인 계정: <strong>{escape(user['email'])}</strong></p><p>이 CLI가 현재 브라우저 세션을 사용하도록 연결합니다. 로그인한 계정과 같은 실험실 API 권한을 사용하며, 기존 로그인 세션이 만료되면 CLI 연결도 만료됩니다.</p><form method="post" action="/api/auth/cli/approve"><input type="hidden" name="code" value="{code}"><div class="actions"><button class="btn btn-primary" name="decision" value="approve">이 CLI 연결 승인</button><button class="btn" name="decision" value="cancel">취소</button></div></form>''')

    @router.post('/approve')
    async def approve(request: Request):
        browser_access(request)
        auth = settings(request)
        require_same_origin(request,auth)
        raw = await read_body(request,1024)
        if raw is None:
            raise HTTPException(413,'연결 승인 요청이 너무 큽니다.')
        if request.headers.get('content-type','').split(';')[0] != 'application/x-www-form-urlencoded':
            raise HTTPException(415,'브라우저 연결 승인 화면에서 다시 시도하세요.')
        try:
            fields = parse_qs(raw.decode('ascii'))
            code, decision = fields['code'][0], fields['decision'][0]
        except (ValueError,KeyError,UnicodeError):
            raise HTTPException(422,'연결 승인 코드를 확인하세요.') from None
        if decision not in {'approve','cancel'}:
            raise HTTPException(422,'연결 승인 여부를 확인하세요.')
        user = google_user(request)
        name = '__Host-rag_google_session' if auth.origin.startswith('https://') else 'rag_google_session'
        cookie = request.cookies.get(name)
        if not user or not cookie:
            raise HTTPException(401,'Google 로그인이 필요합니다.')
        connections(request).approve(code,{'origin':auth.origin,'cookie_name':name,'cookie_value':cookie,
                                          'owner':user['email']} if decision=='approve' else None)
        return _page('CLI 연결 승인 완료' if decision=='approve' else 'CLI 연결 취소',
                     '<p class="status-text" role="status">터미널로 돌아가세요. 이 창은 닫아도 됩니다.</p>')

    app.include_router(router)
