
from sqlalchemy import select
from app.storage.models import McpCredential
import base64
import hashlib
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

MCP_ORIGIN = "https://mcp.example.test"
RESOURCE = MCP_ORIGIN + "/mcp"
ACCEPT = "application/json, text/event-stream"
CALLBACK = "https://chatgpt.com/connector/oauth/test-callback"
GEMINI_CALLBACK = "https://oauth-redirect.googleusercontent.com/r/brother-rag-mcp-example-test"
VERIFIER = "test-code-verifier-with-43-plus-characters-for-pkce"


def test_frozen_results_over_authenticated_mcp(lab_env, monkeypatch):
    from app.api.auth import current_owner
    from app.api.main import app
    from app.mcp.server import create_app
    from app.storage import db

    monkeypatch.setenv("RAG_MCP_PUBLIC_URL", MCP_ORIGIN)
    monkeypatch.setenv("RAG_MCP_LAB_URL", "https://lab.example.test")
    client = TestClient(app)
    work = client.post("/api/rag-work", json={"source_file": "sample_manual.pdf", "question": "토너 교체"}).json()
    root = f"/api/rag-work/{work['work_id']}"
    pins = f"{root}/mcp-snapshots"
    connection = "/api/rag-work/mcp/connection"
    library = "/api/rag-work/mcp/snapshots"
    assert client.post(pins, json={"revision": 0}).status_code == 422
    steps = client.get("/api/rag-work/catalog").json()["workflow"]
    parse = next(stage["config"] for stage in steps if stage["key"] == "parse")
    assert client.post(f"{root}/steps/parse", json={"revision": 0, "config": parse}).is_success
    before = client.get(f"{root}/steps/parse").json()["result"]["attempt_id"]
    snapshot = client.post(pins, json={"revision": 1}).json()
    assert client.post(pins, json={"revision": 1}).json() == snapshot
    assert client.get(library).json() == {"url": RESOURCE, "snapshots": [snapshot], "next_offset": None}
    assert client.post(pins, json={"revision": 0}).status_code == 409
    assert client.post(pins, json={"revision": 1, "side": "baseline"}).status_code == 422
    app.dependency_overrides[current_owner] = lambda: "another-member"
    try:
        assert client.post(pins, json={"revision": 1}).status_code == 404
        assert client.get(library).json()["snapshots"] == []
    finally:
        app.dependency_overrides.pop(current_owner)

    changed = {**parse, "params": {**parse["params"], "strip_breadcrumb": False}}
    assert client.post(f"{root}/steps/parse", json={"revision": 1, "config": changed}).is_success
    assert client.get(f"{root}/steps/parse").json()["result"]["attempt_id"] != before
    approval = client.post(connection)
    assert approval.status_code == 200 and approval.headers["Cache-Control"] == "no-store"
    grant = approval.json()["code"]
    assert grant not in client.get(library).text

    with TestClient(create_app(), base_url=MCP_ORIGIN, follow_redirects=False) as mcp:
        def rpc(method, params=None, token=None):
            headers = {"Accept": ACCEPT}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            return mcp.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
            })

        unauthorized = rpc("tools/list")
        assert unauthorized.status_code == 401
        assert "oauth-protected-resource/mcp" in unauthorized.headers["WWW-Authenticate"]
        assert mcp.get("/.well-known/oauth-protected-resource/mcp").json()["resource"] == RESOURCE
        assert mcp.get("/.well-known/oauth-protected-resource").json()["resource"] == RESOURCE
        assert "none" in mcp.get("/.well-known/oauth-authorization-server").json()["token_endpoint_auth_methods_supported"]
        def register(redirect):
            return mcp.post("/register", json={
                "redirect_uris": [redirect], "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            })
        assert register("https://outside.example.test/callback").status_code == 400
        assert register("https://claude.ai/api/mcp/auth_callback").status_code == 201
        assert register("http://127.0.0.1:45211/callback/codex").status_code == 201
        registered = register(CALLBACK)
        assert registered.status_code == 201, registered.text
        client_id = registered.json()["client_id"]

        challenge = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
        auth_params = {
            "response_type": "code", "client_id": client_id, "redirect_uri": CALLBACK,
            "code_challenge": challenge, "code_challenge_method": "S256", "state": "mcp-client-state",
            "scope": "rag:read", "resource": RESOURCE,
        }
        invalid_resource = mcp.get("/authorize", params={**auth_params, "resource": "https://wrong.test/mcp"})
        assert "error=invalid_request" in invalid_resource.headers["location"]
        auth = mcp.get("/authorize", params=auth_params)
        assert auth.status_code == 302, auth.text
        waiting = urlparse(auth.headers["location"])
        csrf = parse_qs(waiting.query)["request"][0]
        assert mcp.get(waiting.path, params={"request": csrf}).status_code == 200
        assert mcp.post("/connect", data={"request": csrf, "approval": grant}).status_code == 403
        accepted = mcp.post("/connect", headers={"Origin": MCP_ORIGIN}, data={"request": csrf, "approval": grant})
        assert accepted.status_code == 303, accepted.text
        callback = urlparse(accepted.headers["location"])
        assert callback.netloc == "chatgpt.com"
        assert mcp.post("/connect", headers={"Origin": MCP_ORIGIN},
                        data={"request": csrf, "approval": grant}).status_code == 400
        redirect = parse_qs(callback.query)
        assert redirect["state"] == ["mcp-client-state"]
        request = {"grant_type": "authorization_code", "client_id": client_id, "redirect_uri": CALLBACK,
                   "code_verifier": VERIFIER, "code": redirect["code"][0], "resource": RESOURCE}
        assert mcp.post("/token", data={**request, "code_verifier": "a" * 50}).status_code == 400
        exchange = mcp.post("/token", data=request)
        assert exchange.status_code == 200, exchange.text
        assert mcp.post("/token", data=request).status_code == 400
        tokens = exchange.json()
        access = tokens["access_token"]

        init = rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                  "clientInfo": {"name": "test", "version": "1"}}, access)
        assert init.status_code == 200 and init.json()["result"]["serverInfo"]["name"] == "Brother RAG Lab"
        tools = rpc("tools/list", token=access).json()["result"]["tools"]
        assert {tool["name"] for tool in tools} == {"list_snapshots", "get_snapshot", "read_stage", "search", "fetch"}
        assert all(tool["annotations"]["readOnlyHint"] for tool in tools)

        def call(name, **arguments):
            body = rpc("tools/call", {"name": name, "arguments": arguments}, access).json()["result"]
            assert not body.get("isError"), body
            return body["structuredContent"]

        assert call("get_snapshot")["snapshot_id"] == snapshot["snapshot_id"]
        assert call("list_snapshots")["snapshots"][0]["snapshot_id"] == snapshot["snapshot_id"]
        parsed = call("read_stage", stage="parse", offset=2, limit=1)
        assert parsed["attempt_id"] == before and parsed["next_offset"] == 3
        assert "TS-05" in parsed["rows"][0]["text"]
        hits = call("search", query="TS-05")["results"]
        evidence = call("fetch", id=hits[0]["id"])
        assert evidence["metadata"]["pdf_pages"] == [3] and "TS-05" in evidence["text"]
        assert hits[0]["id"] == f"{snapshot['snapshot_id']}/{evidence['metadata']['stage']}:2"
        invalid_id = rpc("tools/call", {"name": "fetch", "arguments": {"id": "parse:2"}}, access).json()["result"]
        assert invalid_id["isError"]
        lab_evidence = client.get(evidence["url"].replace("https://lab.example.test", "")).json()
        assert {**lab_evidence, "id": evidence["id"]} == evidence

        refreshed_request = {"grant_type": "refresh_token", "client_id": client_id,
                             "refresh_token": tokens["refresh_token"]}
        refreshed = mcp.post("/token", data=refreshed_request)
        assert refreshed.status_code == 200, refreshed.text
        assert mcp.post("/token", data=refreshed_request).status_code == 400
        assert client.delete(connection).status_code == 204
        assert client.get(library).json()["snapshots"] == [snapshot]
        assert rpc("tools/list", token=access).status_code == 401
        assert rpc("tools/list", token=refreshed.json()["access_token"]).status_code == 401

        registered = register(GEMINI_CALLBACK)
        assert registered.status_code == 201, registered.text
        assert register("https://oauth-redirect.googleusercontent.com.evil.test/r/app").status_code == 400
        assert register("https://oauth-redirect.googleusercontent.com/other-path").status_code == 400
        client_id = registered.json()["client_id"]
        approval = client.post(connection)
        assert approval.is_success and approval.headers["Cache-Control"] == "no-store"
        auth = mcp.get("/authorize", params={**auth_params, "client_id": client_id, "redirect_uri": GEMINI_CALLBACK})
        csrf = parse_qs(urlparse(auth.headers["location"]).query)["request"][0]
        consent = mcp.post("/connect", headers={"Origin": MCP_ORIGIN},
                           data={"request": csrf, "approval": approval.json()["code"]})
        callback = urlparse(consent.headers["location"])
        redirect = parse_qs(callback.query)
        assert callback.netloc == "oauth-redirect.googleusercontent.com"
        assert redirect["iss"] == [mcp.get("/.well-known/oauth-authorization-server").json()["issuer"]]
        exchange = mcp.post("/token", data={**request, "client_id": client_id, "redirect_uri": GEMINI_CALLBACK,
                                            "code": redirect["code"][0]})
        assert exchange.is_success, exchange.text
        tokens = exchange.json()
        access = tokens["access_token"]
        assert call("list_snapshots")["snapshots"] == [snapshot]

        later = client.post(pins, json={"revision": 2}).json()
        assert call("get_snapshot")["snapshot_id"] == later["snapshot_id"]
        assert call("read_stage", stage="parse", snapshot_id=snapshot["snapshot_id"])["attempt_id"] == before
        hits = call("search", query="TS-05")["results"]
        assert {hit["id"].split("/")[0] for hit in hits} == {snapshot["snapshot_id"], later["snapshot_id"]}
        scoped = call("search", query="TS-05", snapshot_ids=[snapshot["snapshot_id"]], source_files=["sample_manual.pdf"])
        assert {hit["snapshot_id"] for hit in scoped["results"]} == {snapshot["snapshot_id"]}
        assert scoped["scope"]["selection"] == "explicit_snapshot_ids"
        assert [pin["snapshot_id"] for pin in scoped["scope"]["snapshots"]] == [snapshot["snapshot_id"]]
        assert scoped["scope"]["snapshots"][0]["evidence_stage"] == "parse"
        assert scoped["scope"]["snapshots"][0]["source_files"] == ["sample_manual.pdf"]
        assert call("search", query="TS-05", source_files=["unselected.pdf"])["results"] == []
        assert call("read_stage", stage="parse", snapshot_id=snapshot["snapshot_id"])["snapshot"] == snapshot
        assert rpc("tools/call", {"name": "search", "arguments": {"query": "TS-05", "snapshot_ids": []}}, access).json()["result"]["isError"]
        assert call("fetch", id=hits[0]["id"])["id"] == hits[0]["id"]

        app.dependency_overrides[current_owner] = lambda: "another-member"
        try:
            assert client.get(library).json()["snapshots"] == []
            another = client.post("/api/rag-work", json={"source_file": "sample_manual.pdf", "question": "급지함"}).json()
            another_root = f"/api/rag-work/{another['work_id']}"
            assert client.post(f"{another_root}/steps/parse", json={"revision": 0, "config": parse}).is_success
            hidden = client.post(f"{another_root}/mcp-snapshots", json={"revision": 1}).json()
            assert client.delete(connection).status_code == 204
        finally:
            app.dependency_overrides.pop(current_owner)
        assert call("list_snapshots")["snapshots"] == [later, snapshot]
        for name, args in [("get_snapshot", {"snapshot_id": hidden["snapshot_id"]}),
                           ("search", {"query": "TS-05", "snapshot_ids": [snapshot["snapshot_id"], hidden["snapshot_id"]]}),
                           ("fetch", {"id": f"{hidden['snapshot_id']}/parse:2"})]:
            assert rpc("tools/call", {"name": name, "arguments": args}, access).json()["result"]["isError"]

        refresh = tokens["refresh_token"]
        refreshed_request = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh}
        first_refresh = mcp.post("/token", data=refreshed_request).json()
        assert first_refresh["refresh_token"] == refresh
        assert mcp.post("/token", data=refreshed_request).json()["refresh_token"] == refresh
        refresh_row = db.row(select(McpCredential.expires_at).where(McpCredential.kind == "refresh"))
        assert refresh_row["expires_at"] == 0
        with monkeypatch.context() as auth:
            auth.setenv("GOOGLE_OAUTH_ENABLED", "1")
            auth.setenv("GOOGLE_OAUTH_ALLOWED_EMAILS", "different-member@example.test")
            auth.setenv("GOOGLE_OAUTH_HOSTED_DOMAINS", "")
            assert rpc("tools/list", token=first_refresh["access_token"]).status_code == 401
            assert mcp.post("/token", data=refreshed_request).status_code == 400
        assert client.delete(connection).status_code == 204
        assert client.get(library).json()["snapshots"] == [later, snapshot]
        assert rpc("tools/list", token=first_refresh["access_token"]).status_code == 401
        assert mcp.post("/token", data=refreshed_request).status_code == 400
