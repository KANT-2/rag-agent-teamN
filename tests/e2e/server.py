"""Isolated E2E app/worker, with deterministic external OpenAI HTTP responses.

Never imported by the production app. No real credentials or network calls.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
from starlette.responses import FileResponse  # noqa: E402
from starlette.routing import Route  # noqa: E402


def external(method, url, **kwargs):
    """Keep HTTP payload parsing, ORM persistence, queue and providers real."""
    body = kwargs.get("json", {})
    request = httpx.Request(method, str(url))
    if "/models" in str(url):
        result = {"data": [{"id": name} for name in ("gpt-4.1-mini", "gpt-5.4-mini", "text-embedding-3-small")]}
    elif "/embeddings" in str(url):
        from app.core.embedding.embedders import HashEmbedder
        texts = body["input"]
        if isinstance(texts, str):
            texts = [texts]
        dim = body.get("dimensions") or 1536
        # Stable, nonzero vectors with the requested OpenAI dimensions.
        vectors = HashEmbedder(dim=dim).embed_passages(texts)
        result = {"data": [{"index": i, "embedding": row.tolist()} for i, row in enumerate(vectors)],
                  "model": body["model"], "usage": {"total_tokens": 10}}
    elif "/chat/completions" in str(url):
        from app.core.generation.providers import MockProvider
        answer = MockProvider().generate(body["messages"], "mock", None, 1000).text
        result = {"model": body["model"], "choices": [{"message": {"content": answer}, "finish_reason": "stop"}],
                  "usage": {"prompt_tokens": 10, "completion_tokens": 20}}
    else:
        raise AssertionError(f"Unexpected external HTTP: {method} {url}")
    with (Path(os.environ["E2E_DIR"]) / "provider-calls.jsonl").open("a") as stream:
        stream.write(json.dumps({"method": method, "url": str(url), "model": body.get("model")}) + "\n")
    return httpx.Response(200, json=result, request=request)


httpx.get = lambda url, **kwargs: external("GET", url, **kwargs)
httpx.post = lambda url, **kwargs: external("POST", url, **kwargs)
from app.core import http as external_http
external_http._post = lambda url, **kwargs: external("POST", url, **kwargs)

from app.config import get_settings  # noqa: E402
from app.submission import selection  # noqa: E402

selection.OFFICIAL_DOCUMENTS = tuple(
    selection.OfficialDocument(f"E2E-{i}", name, (), hashlib.sha256(path.read_bytes()).hexdigest(), 5)
    for i, name in enumerate(("sample_manual.pdf", "second_manual.pdf"))
    for path in [get_settings().pdf_dir / name]
)

if __name__ == "__main__" and "worker" in sys.argv:
    from app.workers.worker import main
    main(poll_seconds=0.05)
else:
    from app.api.main import app

    async def bundle(request):
        return FileResponse(Path(os.environ["E2E_DIR"]) / "react-app.js")

    app.router.routes.insert(0, Route("/assets/react-app.js", bundle))

    from fastapi import Body

    @app.post("/test-only/paused-comparison")
    def interrupted_comparison(body: dict = Body()):
        from app.experiments import setup
        # A tab closed after creating a pair and before scheduling background work.
        return setup.create_comparison(setup.Comparison.model_validate(body), "local", "sk-e2e-test-key")

    if os.environ.get("E2E_GOOGLE") == "1":
        from fastapi import Request
        from app.accounts import AccountPolicy
        from app.api.auth import GoogleAuth, SESSION_USER, configure_google
        origin = os.environ["E2E_URL"]
        configure_google(app, GoogleAuth("e2e-id", "e2e-secret", "s" * 48,
                         origin + "/api/auth/google/callback", origin,
                         AccountPolicy(True, frozenset({"alice@example.test", "bob@example.test"}), frozenset())))

        @app.get("/test-only/login/{email}")
        def test_login(email: str, request: Request):
            assert email in {"alice@example.test", "bob@example.test"}
            request.session[SESSION_USER] = {"sub": email, "email": email, "email_verified": True}
            return {"ok": True}
