"""Explicit reuse of an existing, expiring Google browser session by the CLI.

This does not mint another API credential. The server verifies the same signed
session and expiry it uses in the browser. Session values never go in argv/env.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import tempfile


def cookie_name(url: str) -> str:
    return '__Host-rag_google_session' if url.startswith('https://') else 'rag_google_session'


def _validated(data: dict, origin: str) -> str:
    if not isinstance(data, dict) or data.get('origin') != origin:
        raise ValueError('로그인 세션 파일의 서버 주소가 RAG_LAB_URL과 다릅니다.')
    if data.get('cookie_name') != cookie_name(origin):
        raise ValueError('이 서버의 Google 로그인 세션 쿠키가 아닙니다.')
    value = data.get('cookie_value')
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_./+=-]{1,8192}', value):
        raise ValueError('로그인 세션 쿠키 형식을 확인하세요.')
    return f"{data['cookie_name']}={value}"


def load(path: str | Path, origin: str) -> str:
    # Reject symlinks, shared credentials, and oversized files before reading.
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(path, flags)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 16_384:
                raise ValueError('로그인 세션은 16KB 이하의 일반 파일이어야 합니다.')
            if os.name == 'posix' and (info.st_uid != os.getuid() or info.st_mode & 0o077):
                raise ValueError('로그인 세션 파일은 본인만 읽도록 chmod 600으로 보호하세요.')
            try:
                data = json.loads(stream.read(16_385))
            except (ValueError, UnicodeError):
                raise ValueError('로그인 세션 파일을 읽을 수 없습니다.') from None
        return _validated(data, origin)
    except OSError:
        raise ValueError('로그인 세션 파일을 안전하게 열 수 없습니다.') from None


def save(path: str | Path, origin: str, value: str) -> Path:
    from app.api.http import secure_url
    parsed = secure_url(origin)
    if parsed is None or parsed.path not in ('', '/'):
        raise ValueError('경로 없는 HTTPS 서버 주소가 필요합니다 (로컬은 HTTP 허용).')
    origin = origin.rstrip('/')
    data = {'origin': origin, 'cookie_name': cookie_name(origin), 'cookie_value': value}
    _validated(data, origin)
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(data, stream)
            stream.close()
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target
