"""MCP 연결 화면 (/connect): 클라이언트의 연결 요청을 Lab 에서 받은 일회용 승인 코드로 승인한다."""
from __future__ import annotations

import html
from urllib.parse import parse_qs

from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from app.api.http import read_body
from app.mcp.oauth import GOOGLE_CALLBACK_HOSTS, SnapshotOAuth

FORM_ORIGINS = " ".join(["https://chatgpt.com", "https://claude.ai",
                         *(f"https://{host}" for host in GOOGLE_CALLBACK_HOSTS),
                         "http://127.0.0.1:*", "http://localhost:*"])
PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
                   "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
                   f"form-action 'self' {FORM_ORIGINS}"}
MAX_FORM_BYTES = 1024


def _text(message: str, status_code: int) -> PlainTextResponse:
    return PlainTextResponse(message, status_code=status_code, headers=PRIVATE_HEADERS)


def _page(lab: str, pending: str, error: str = "") -> HTMLResponse:
    note = f"<p role='alert'>{html.escape(error)}</p>" if error else ""
    return HTMLResponse(
        "<!doctype html><html lang='ko'><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Brother RAG Lab MCP 연결</title><main><h1>고정 결과 연결</h1>"
        f"<p><a href='{html.escape(lab, quote=True)}' target='_blank' rel='noopener noreferrer'>Brother RAG Lab</a>"
        " 단계별 작업의 MCP 연결에서 일회용 승인 코드를 복사하세요.</p>"
        "<p>승인한 클라이언트는 Lab에서 고정한 결과를 읽을 수 있습니다.</p>"
        f"{note}<form method='post' action='/connect'>"
        f"<input type='hidden' name='request' value='{html.escape(pending, quote=True)}'>"
        "<label>승인 코드 <input name='approval' type='password' maxlength='128' autocomplete='off' required></label> "
        "<button type='submit'>읽기 승인</button></form></main></html>",
        status_code=400 if error else 200, headers=PRIVATE_HEADERS,
    )


def connect_endpoint(oauth: SnapshotOAuth, origin: str, lab: str):
    """origin: 이 MCP 서버의 출처 (승인 양식은 같은 출처에서만 받는다). lab: 승인 코드를 받을 Lab 주소."""

    async def connect(request: Request) -> Response:
        if request.method == "GET":
            pending = request.query_params.get("request", "")
            if not oauth.pending(pending):
                return _text("연결 요청이 만료되었습니다. 클라이언트에서 다시 연결하세요.", 400)
            return _page(lab, pending)
        if request.headers.get("origin") != origin:
            return _text("연결 화면에서 다시 시도하세요.", 403)
        if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
            return _text("지원하지 않는 요청입니다.", 415)
        body = await read_body(request, MAX_FORM_BYTES)
        if body is None:
            return _text("요청이 너무 큽니다.", 413)
        try:
            fields = parse_qs(body.decode("utf-8", errors="replace"), max_num_fields=8)
        except ValueError:
            return _text("지원하지 않는 요청입니다.", 400)
        pending = fields.get("request", [""])[0]
        callback = oauth.approve(pending, fields.get("approval", [""])[0].strip())
        if callback is None:
            return _page(lab, pending, "승인 코드나 연결 요청이 만료되었습니다. 코드를 확인하고 다시 시도하세요.")
        return RedirectResponse(callback, status_code=303, headers=PRIVATE_HEADERS)

    return connect
