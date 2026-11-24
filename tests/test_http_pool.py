"""Connection pooling must not retain credentials/cookies, and attempts stay request-local."""
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.core import http


def test_one_client_reused_without_cross_account_credentials_or_cookies(monkeypatch):
    http.close_http_client()
    requests = []
    real_client = httpx.Client
    created = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={}, headers={"Set-Cookie": "session=private; Path=/"})

    def factory(**kwargs):
        client = real_client(transport=httpx.MockTransport(handle), **kwargs)
        created.append(client)
        return client

    monkeypatch.setattr(http.httpx, "Client", factory)
    try:
        for key in ("first-key", "second-key"):
            http.post_with_retry("https://api.example.test/v1/test", json={},
                                 headers={"Authorization": "Bearer " + key}, timeout=2)
        assert len(created) == 1
        assert [r.headers["authorization"] for r in requests] == ["Bearer first-key", "Bearer second-key"]
        assert all("cookie" not in r.headers for r in requests)
        assert not list(created[0].cookies)
        assert "authorization" not in created[0].headers
    finally:
        http.close_http_client()
    assert created[0].is_closed


def test_retry_attempts_record_status_and_transport_error_without_request_data(monkeypatch):
    responses = [httpx.Response(429), httpx.Response(200)]
    monkeypatch.setattr(http, "_post", lambda *a, **k: responses.pop(0))
    monkeypatch.setattr(http.time, "sleep", lambda _: None)
    with http.collect_http_attempts() as records:
        http.post_with_retry("https://secret.example.test", json={"secret": "private-body"},
                             headers={"Authorization": "private-key"}, timeout=2)
    assert [r["status_code"] for r in records] == [429, 200]
    assert [r["retry_attempt"] for r in records] == [1, 2]
    assert all(r["latency_ms"] >= 0 for r in records)
    assert "private" not in str(records) and "secret.example" not in str(records)

    def fail(*a, **k):
        raise httpx.ReadTimeout("private-key")

    monkeypatch.setattr(http, "_post", fail)
    with http.collect_http_attempts() as errors, pytest.raises(httpx.ReadTimeout):
        http.post_with_retry("https://example.test", json={}, headers={}, timeout=2)
    assert errors[0]["error_type"] == "ReadTimeout"
    assert "private-key" not in str(errors)
    assert http._attempts.get() is None


def test_attempt_collectors_do_not_mix_concurrent_requests(monkeypatch):
    monkeypatch.setattr(http, "_post", lambda *a, **k: httpx.Response(k["json"]["status"]))

    def run(status):
        with http.collect_http_attempts() as records:
            http.post_with_retry("https://example.test", json={"status": status}, headers={}, timeout=2)
        return records

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, [200, 400]))
    assert [[r["status_code"] for r in result] for result in results] == [[200], [400]]



def test_nested_collectors_merge_failures_once_and_renumber_parent(monkeypatch):
    monkeypatch.setattr(http, "_post", lambda *a, **k: httpx.Response(k["json"]["status"]))

    def post(status):
        http.post_with_retry("https://private.example.test", json={"status": status},
                             headers={"Authorization": "private-key"}, timeout=2)

    with http.collect_http_attempts() as outer:
        post(200)
        with pytest.raises(RuntimeError, match="nested failure"):
            with http.collect_http_attempts() as inner:
                post(400)
                # A snapshot must whitelist fields even if a caller adds diagnostics.
                inner[0]["headers"] = {"Authorization": "private-key"}
                inner[0]["url"] = "https://private.example.test"
                inner[0]["body"] = "private-body"
                with http.collect_http_attempts() as deepest:
                    post(401)
                    raise RuntimeError("nested failure")
        post(200)

    assert [r["status_code"] for r in outer] == [200, 400, 401, 200]
    assert [r["sequence"] for r in outer] == [1, 2, 3, 4]
    assert [r["sequence"] for r in inner] == [1, 2]
    assert [r["sequence"] for r in deepest] == [1]
    assert outer[1] is not inner[0] and inner[1] is not deepest[0]
    assert "private" not in str(outer)
    assert http._attempts.get() is None
