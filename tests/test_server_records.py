"""Server execution returns complete, private output; only a git commit publishes a record."""
import io
import json
from contextlib import redirect_stdout

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import NoResultFound

from tests.conftest import write_dataset


def test_server_runs_full_pipeline_keeps_outputs_private_and_exports_build_trace(lab_env, test_cfg, monkeypatch):
    from app.records import execution, export, store
    from app.records.files import verify
    from app.workers import queue, worker

    monkeypatch.setattr(export, "code_state", lambda: ({"commit": "a" * 40, "dirty": False}, ""))
    write_dataset(lab_env, [{"question_id": "q1", "question": "용지 걸림", "gold_pdf_pages": [2]}], "server_dev")
    job = execution.request(execution.RunRequest(config_yaml=test_cfg.to_yaml(), dataset="server_dev",
                            title="서버 실험", generate=False), "alice", "sk-test-private")
    assert job["kind"] == queue.RUN_RECORD and "sk-test-private" not in str(job)
    # The worker must evaluate the requested snapshot, even if the shared file changes later.
    write_dataset(lab_env, [{"question_id": "changed", "question": "다른 질문"}], "server_dev")
    assert worker.run_next()
    done = queue.get(job["job_id"])
    assert done["status"] == "done", done["error"]
    assert done["result"]["published"] is False and queue.credential(job["job_id"]) is None
    assert store.list_records()["total"] == 0
    root = execution.result_file(job["job_id"], "alice", "record.json").parent
    manifest = verify(root)
    assert manifest.dataset.cases == 1 and "agent" not in manifest.dump() and not manifest.generate
    assert '"q1"' in (root / "dataset.jsonl").read_text()
    assert {"index/docs.jsonl", "index/chunks.jsonl", "index/vectors.npy", "stages/dense_retrieval.jsonl"} <= set(manifest.files)
    build = [json.loads(line) for line in (root / "index/build_trace.jsonl").read_text().splitlines()]
    assert build and all("input" in row and "output" in row and "config" in row for row in build)
    with pytest.raises(NoResultFound):
        execution.result_file(job["job_id"], "bob", "record.json")
    with pytest.raises(NoResultFound):
        execution.result_file(job["job_id"], "alice", "../../.env")
    store.ingest_directory(root, "alice")  # Simulate an indexed copy to check vector inspection.
    vectors = store.vector_rows(manifest.record_id, "index/vectors.npy", 1, 1)
    assert vectors["shape"][1] == 64 and len(vectors["items"]) == 1 and len(vectors["items"][0]) == 64
    # Jobs finished before replays existed only carry record_id; their downloads must still resolve.
    legacy = {**done, "result": {"record_id": root.name}}
    monkeypatch.setattr(queue, "get", lambda *args, **kwargs: legacy)
    assert execution.result_file(job["job_id"], "alice", "record.json") == root / "record.json"
    with pytest.raises(NoResultFound):
        execution.result_file(job["job_id"], "alice", "../../.env")


def test_server_rejects_invalid_requests_before_enqueuing(lab_env, test_cfg):
    from app.records.execution import RunRequest, request
    from app.workers import queue
    with pytest.raises(ValidationError):
        RunRequest(config_yaml=test_cfg.to_yaml(), dataset="../../private", title="bad")
    case = json.dumps({"question_id": "same", "question": "질문"}, ensure_ascii=False)
    with pytest.raises(ValueError, match="중복"):
        request(RunRequest(config_yaml=test_cfg.to_yaml(), dataset="dev", title="duplicate",
                           dataset_jsonl=case + "\n" + case), "alice")
    with pytest.raises(ValueError, match="SHA-256"):
        request(RunRequest(config_yaml=test_cfg.to_yaml(), dataset="dev", title="bad input",
                           input_blobs={"a" * 64: "changed"}), "alice")
    assert queue.list_team() == []


def test_replay_only_job_downloads_match_the_exported_attempt(lab_env, monkeypatch):
    from app.records import execution
    from app.records.files import RecordWriter
    from app.replays.export import from_record
    from app.workers import queue

    job_id = "job_retried"
    work = execution.directory(job_id)
    for attempt in ("first", "retry"):
        writer = RecordWriter(work / "out")
        writer.write_text("notes.md", attempt)
        manifest = writer.finish(kind="attachment", title="서버 실험", author="alice",
                                 created_at="2026-11-27T00:00:00Z",
                                 source={"job_id": job_id, "experiment_id": attempt})
    replay = from_record(writer.dir, work / "assets")
    monkeypatch.setattr(queue, "get", lambda *args, **kwargs: {"status": "done", "result": {"replay_id": replay["id"]}})
    assert execution.result_file(job_id, "alice", "record.json").parent.name == manifest.record_id
    assert execution.result_file(job_id, "alice", "notes.md").read_text() == "retry"
    assert execution.result_file(job_id, "alice", replay["path"]) == work / "assets" / replay["path"]


def test_cli_sends_experiment_to_server_without_running_local_pipeline(lab_env, test_cfg, monkeypatch):
    from app.records import cli
    from app.experiments import runner
    write_dataset(lab_env, [{"question_id": "q1", "question": "질문"}], "remote_dev")
    config = lab_env / "request.yaml"
    config.write_text(test_cfg.to_yaml())
    seen = []
    class Client:
        def run(self, body, key):
            seen.append(body)
            return {"job_id": "job_remote"}
        def wait_run(self, job_id, progress):
            assert job_id == "job_remote"
            return {"record_id": "rec_remote", "metrics": {"n_questions": 1}, "published": False}
        def download_run(self, job_id, out):
            return out / "rec_remote"
    monkeypatch.setattr(cli, "_client", lambda: Client())
    monkeypatch.setattr(runner, "run_experiment", lambda *a, **k: pytest.fail("local computation"))
    monkeypatch.setenv("RAG_LAB_URL", "https://lab.example.com")
    result = io.StringIO()
    with redirect_stdout(result):
        cli.main(["run", "--config", str(config), "--dataset", "remote_dev", "--title", "서버 요청", "--no-generate"])
    assert seen[0]["generate"] is False and seen[0]["dataset"] == "remote_dev"
    assert json.loads(seen[0]["dataset_jsonl"])["question_id"] == "q1"
    assert json.loads(result.getvalue())["published"] is False


def test_client_download_verifies_files_before_publishing_locally(tmp_path):
    from app.records.client import LabClient
    from app.records.files import RecordWriter, verify
    writer = RecordWriter(tmp_path / "server")
    writer.write_text("notes.md", "committed source\n")
    manifest = writer.finish(kind="attachment", title="result", author="alice", created_at="2026-11-27T00:00:00Z",
                             agent={"tool": "codex"})
    corrupt = [False]
    def respond(request):
        if request.url.path.endswith("/job_remote"):
            return httpx.Response(200, json={"status":"done", "result":{}})
        if request.url.path.endswith("record.json"):
            return httpx.Response(200, json=manifest.dump())
        return httpx.Response(200, content=b"bad" if corrupt[0] else b"committed source\n")
    client = LabClient("https://lab.example.com")
    client.http.close()
    client.http = httpx.Client(base_url="https://lab.example.com/api", transport=httpx.MockTransport(respond))
    path = client.download_run("job_remote", tmp_path / "download")
    assert verify(path).record_id == manifest.record_id
    corrupt[0] = True
    with pytest.raises(ValueError, match="검증 실패"):
        client.download_run("job_remote", tmp_path / "corrupt")
    assert not (tmp_path / "corrupt" / manifest.record_id).exists()


def test_publisher_identity_is_authenticated_and_separate_from_commit_author(lab_env, monkeypatch):
    from app.errors import Conflict
    from app.records import store
    from app.records.files import RecordWriter
    from tests.test_records import git, make_team_repo
    ids = []
    def populate(work):
        writer = RecordWriter(work / "records")
        writer.write_text("notes.md", "shared\n")
        manifest = writer.finish(kind="attachment", title="기록", author="original", created_at="2026-11-27T00:00:00Z")
        ids.append(manifest.record_id)
    work, remote = make_team_repo(lab_env / "publisher", populate)
    monkeypatch.setenv("RAG_RECORD_GIT_REMOTE", str(remote))
    publication = {"record_id": ids[0], "branch": "main", "commit": git(work, "rev-parse", "HEAD")}
    store.sync("alice@example.com", publication=publication)
    record = store.get_record(ids[0])
    assert record["shared_by"] is None and record["owner"] == "agent@example.com"
    assert record["attribution"]["pusher"] is None and not record["attribution"]["pusher_verified"]
    assert record["shared_commit"] == publication["commit"]
    # A newer remote tip still contains the original publication commit.
    git(work, "commit", "--allow-empty", "-q", "-m", "Later source change")
    git(work, "push", "-q", "origin", "main")
    store.sync("bob@example.com", publication=publication)
    assert store.get_record(ids[0])["shared_commit"] == publication["commit"]
    store.sync("worker")
    assert store.get_record(ids[0])["shared_by"] is None
    with pytest.raises(Conflict):
        store.sync("bob@example.com", publication={**publication, "commit": "b" * 40})
    assert store.get_record(ids[0])["shared_by"] is None
