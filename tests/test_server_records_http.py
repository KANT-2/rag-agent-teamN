"""Live HTTP integration for server computation → download → git push → committed data inspection."""
import os
import shutil
import socket
import subprocess
import sys
import time

import httpx
import pytest

from tests.conftest import write_dataset


@pytest.mark.integration
def test_http_server_run_then_git_publish_and_inspect(lab_env, test_cfg):
    from app.config import ROOT
    from app.records.client import LabClient
    from app.records.files import verify
    from tests.test_records import git
    work, remote = lab_env / "team", lab_env / "remote.git"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "commit", "--allow-empty", "-q", "-m", "init")
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(remote)], check=True)
    git(work, "remote", "add", "origin", str(remote))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    write_dataset(lab_env, [{"question_id": "q1", "question": "용지가 걸렸어요", "gold_pdf_pages": [2]}], "http_dev")
    env = {**os.environ, "RAG_SKIP_DOTENV": "1", "GOOGLE_OAUTH_ENABLED": "0", "OPENAI_API_KEY": "",
           "QDRANT_URL": "", "RAG_RECORD_GIT_REMOTE": str(remote), "RAG_RECORD_SYNC_SECONDS": "0"}
    log = (lab_env / "http-server.log").open("w")
    processes = []
    try:
        processes.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.api.main:app", "--host",
            "127.0.0.1", "--port", str(port), "--no-access-log"], env=env, cwd=ROOT, stdout=log, stderr=log))
        processes.append(subprocess.Popen([sys.executable, "-m", "app.workers.worker", "--child"],
            env=env, cwd=ROOT, stdout=log, stderr=log))
        client = LabClient(f"http://localhost:{port}")
        deadline = time.monotonic() + 20
        while True:
            try:
                if client.http.get("/session").status_code == 200:
                    break
            except httpx.ConnectError:
                pass
            assert time.monotonic() < deadline, (lab_env / "http-server.log").read_text()
            time.sleep(0.1)
        job = client.run({"config_yaml": test_cfg.to_yaml(), "dataset": "http_dev", "title": "HTTP 서버 실험",
                          "generate": False})
        result = client.wait_run(job["job_id"], timeout=40, poll_seconds=0.1)
        assert not result["published"] and client.list()["total"] == 0
        downloaded = client.download_run(job["job_id"], work / "records")
        manifest = verify(downloaded)
        assert "agent" not in manifest.dump()
        git(work, "add", "records")
        git(work, "commit", "-q", "-m", "Publish computed record")
        git(work, "push", "-q", "origin", "main")
        publication = {"record_id": manifest.record_id, "branch": "main", "commit": git(work, "rev-parse", "HEAD")}
        assert client.sync(publication)["added"] == [manifest.record_id]
        record = client.show(manifest.record_id)
        assert record["shared_by"] == "local" and record["owner"] == "agent@example.com"
        build = client.rows(manifest.record_id, "index/build_trace.jsonl")["items"]
        assert build and all("input" in row and "output" in row for row in build)
        vectors = client._call("GET", f"/records/{manifest.record_id}/vectors", params={"offset": 0, "limit": 1})
        assert vectors["shape"][1] == 64 and len(vectors["items"]) == 1
        assert client.list()["total"] == 1
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=15)
        log.close()
