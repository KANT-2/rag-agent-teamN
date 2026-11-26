
from sqlalchemy import func, select, update
from app.storage.models import Job, WorkOutput, WorkTrace
from fastapi.testclient import TestClient


def test_work_uses_multiple_pdfs_and_preserves_document_provenance(lab_env):
    from shutil import copyfile

    import pymupdf

    from app.api.main import app
    from app.workers.worker import run_next
    from app.storage.artifacts import read_jsonl

    first, second = "sample_manual.pdf", "second_manual.pdf"
    pdf_dir = lab_env / "data" / "pdfs"
    with pymupdf.open(pdf_dir / first) as doc:
        doc.delete_pages(3, 4)
        doc[2].insert_text((50, 250), "secondmanual battery calibration", fontsize=10)
        doc.save(pdf_dir / second)

    client = TestClient(app)
    root = "/api/rag-work"
    settings = {row["key"]: row["config"] for row in client.get(f"{root}/catalog").json()["workflow"]}
    assert client.post(root, json={"source_files": []}).status_code == 422
    assert client.post(root, json={"source_files": [first, "missing.pdf"]}).status_code == 404
    created = client.post(root, json={"source_files": [first, second], "question": "무선 LAN secondmanual"})
    assert created.is_success, created.text
    work = created.json()
    assert work["created_by"] == "local"
    assert work["source_files"] == [first, second]
    path = f"{root}/{work['work_id']}"
    settings["bm25"]["step"]["params"].update(top_k=20, tokenizer="whitespace")
    for stage in ("parse", "chunking", "embed", "query", "bm25"):
        response = client.post(f"{path}/steps/{stage}", json={"revision": work["revision"], "config": settings[stage]})
        assert response.is_success, response.text
        work = response.json()["work"]

    assert {row["created_by"] for row in client.get("/api/data/versions/search").json()["records"]} == {"local"}

    def result(stage, filename=second):
        response = client.get(f"{path}/steps/{stage}", params={"preview": True, "pdf_page": 3, "filename": filename})
        assert response.is_success, response.text
        return response.json()["result"]

    parsed, parsed_first = result("parse"), result("parse", first)
    assert parsed["pdf"]["page_count"] == 3 and parsed_first["pdf"]["page_count"] == 5
    assert "secondmanual" in parsed["rows"][0]["text"] and "secondmanual" not in parsed_first["rows"][0]["text"]
    assert parsed["pdf"]["artifact"] != parsed_first["pdf"]["artifact"]
    image = f"{path}/pages/3/image"
    assert client.get(image, params={"filename": second}).content != client.get(image, params={"filename": first}).content
    assert client.get(image, params={"filename": "missing.pdf"}).status_code == 404

    parse_id = parsed["attempt_id"]
    catalog = client.get("/api/data/versions/pdf").json()["records"]
    assert {row["filename"]: row["page_count"] for row in catalog if row["record_id"] == parse_id} == {first: 5, second: 3}
    params = {"kind": "work", "record_id": parse_id, "filename": second}
    history = client.get("/api/labs/history/pdf/result", params={**params, "pdf_page": 3}).json()
    assert history["source_file"] == second and history["result"]["rows"] == parsed["rows"]

    chunked = result("chunking")
    assert chunked["pdf"]["filename"] == second and chunked["rows"]
    assert all(row["source_file"] == second for row in chunked["rows"])
    chunks = client.get("/api/data/versions/chunking/result",
                        params={**params, "record_id": chunked["attempt_id"]}).json()
    assert chunks["documents"] == [first, second] and chunks["parents"][0]["filename"] == second
    same = client.post("/api/data/versions/chunking/matches", json={"source": params, "chunking": settings["chunking"]})
    assert same.is_success and same.json()["selected"] is None
    queued = client.post("/api/data/versions/chunking", json={"source": params, "chunking": settings["chunking"]})
    assert queued.is_success and run_next()
    single = client.get("/api/data/versions/chunking/result",
                        params={"kind": "version", "record_id": queued.json()["job_id"]}).json()
    assert single["documents"] == [second] and single["parents"][0]["filename"] == second

    index = result("embed")["summary"]["index_version"]
    assert {row["source_file"] for row in read_jsonl(f"indexes/{index}/vector_manifest.jsonl")} == {first, second}
    bm25 = result("bm25")
    assert {row["source_file"] for row in bm25["rows"]} == {first, second}
    searched = client.get("/api/data/versions/search/result", params={"kind": "work", "record_id": bm25["attempt_id"]})
    assert searched.is_success, searched.text
    assert searched.json()["pdf_sources"] == {name: {"kind": "work", "record_id": parse_id} for name in (first, second)}

    alias = "copy_manual.pdf"
    copyfile(pdf_dir / first, pdf_dir / alias)
    another = client.post(root, json={"source_files": [first, alias]}).json()
    path = f"{root}/{another['work_id']}"
    parsed_copy = client.post(f"{path}/steps/parse", json={"revision": 0, "config": settings["parse"]})
    assert parsed_copy.is_success, parsed_copy.text
    assert result("parse", alias)["rows"][0]["source_file"] == alias


def test_stage_previews_use_the_test_question_without_mutating_work(lab_env):
    from app.api.main import app
    from app.storage import db

    client = TestClient(app)
    root = "/api/rag-work"
    settings = {row["key"]: row["config"] for row in client.get(f"{root}/catalog").json()["workflow"]}
    work = client.post(root, json={"source_file": "sample_manual.pdf"}).json()
    path = f"{root}/{work['work_id']}"

    def preview(stage, config, question="무선 LAN 설정"):
        return client.post(f"{path}/steps/{stage}/preview", json={
            "revision": work["revision"], "question": question, "config": config,
        })

    assert preview("bm25", settings["bm25"]).status_code == 409
    for stage in ("parse", "chunking", "embed"):
        response = client.post(f"{path}/steps/{stage}", json={"revision": work["revision"], "config": settings[stage]})
        assert response.is_success, response.text
        work = response.json()["work"]

    trace_count = db.scalar(select(func.count()).select_from(WorkTrace))
    embed = preview("query_embedding", {**settings["query_embedding"], "prefix": "질의: "}, "  무선 LAN 설정 ")
    assert embed.is_success, embed.text
    assert embed.json()["summary"]["input_text"] == "질의: 무선 LAN 설정"
    assert embed.json()["summary"]["dimension"] == 256
    assert embed.json()["query"]["raw_question"] == "무선 LAN 설정"

    bm25 = preview("bm25", {"step": {"op": "bm25", "params": {"top_k": 1, "tokenizer": "whitespace"}}})
    assert bm25.is_success, bm25.text
    assert bm25.json()["summary"]["query_tokens"]
    assert len(bm25.json()["rows"]) == 1 and bm25.json()["rows"][0]["pdf_pages"]

    dense = preview("dense", {"step": {"op": "dense", "params": {"top_k": 1}}})
    assert dense.is_success, dense.text
    assert len(dense.json()["rows"]) == 1 and dense.json()["rows"][0]["retrieval_method"] == "dense"
    assert preview("validation", settings["validation"]).is_success
    assert client.get(path).json() == work
    assert db.scalar(select(func.count()).select_from(WorkTrace)) == trace_count

    config = client.get(f"{path}/steps/query/config").json()
    assert config["config"] == settings["query"]
    completed = client.put(f"{path}/steps/query/config", json=config)
    assert completed.is_success and completed.json()["configured"] == ["query"]
    assert completed.json()["completed"] == work["completed"]


def test_generation_accepts_a_question_and_preserves_search_history(lab_env, monkeypatch):
    from app.api.main import app
    from app.experiments import search_catalog
    from app.experiments.workbench import jobs, records
    from app.pipeline.work_steps import StepExecution
    from app.storage import db

    client = TestClient(app)
    root = "/api/rag-work"
    settings = {row["key"]: row["config"] for row in client.get(f"{root}/catalog").json()["workflow"]}
    original, new_question = "무선 LAN 설정", "용지 걸림"
    work = client.post(root, json={"source_file": "sample_manual.pdf"}).json()
    assert work["question"] == ""
    path = f"{root}/{work['work_id']}"

    def step(stage, *, question=None, queued=False):
        suffix = "/start" if queued else ""
        return client.post(f"{path}/steps/{stage}{suffix}", json={
            "config": settings[stage], "revision": work["revision"], "question": question,
        })

    assert step("generation", question=original, queued=True).status_code == 409
    for stage in ("parse", "chunking", "embed"):
        response = step(stage)
        assert response.is_success, response.text
        work = response.json()["work"]

    def saved():
        return records.get_record(work["work_id"], "local")["state"]["outputs"]

    offline = saved()
    assert step("generation", queued=True).status_code == 422
    response = step("generation", question=original, queued=True)
    assert response.status_code == 202 and jobs.run_job(response.json()["job_id"])
    work = client.get(path).json()
    assert work["job"]["status"] == "done"
    previous = saved()
    assert "validation" in work["completed"]
    comparison = client.post(f"{path}/comparison", json={"revision": work["revision"]}).json()
    path = f"{root}/{comparison['work_id']}"
    work = comparison

    def fail_generation(_):
        raise ValueError("generation failed")

    with monkeypatch.context() as patch:
        patch.setattr(StepExecution, "generation", fail_generation)
        response = step("generation", question=new_question, queued=True)
        assert response.status_code == 202 and jobs.run_job(response.json()["job_id"])
    failed = client.get(path).json()
    assert failed["job"]["status"] == "failed"
    assert failed["question"] == original and failed["revision"] == work["revision"]

    response = step("generation", question=f" {new_question} ", queued=True)
    assert response.status_code == 202 and jobs.run_job(response.json()["job_id"])
    work = client.get(path).json()
    current = saved()
    assert work["question"] == new_question
    assert work["job"]["status"] == "done" and work["job"]["invalidated"] == []
    assert {key: current[key] for key in offline} == offline
    assert current["dense"] != previous["dense"]
    assert work["next_stage"] is None

    result = client.get(f"{path}/steps/generation?preview=true").json()
    assert result["result"]["question"] == new_question
    assert result["baseline"]["question"] == original
    history = {row["record_id"]: row["question"] for row in search_catalog.list_searches("local", offset=0, limit=30)["records"]}
    assert history[previous["dense"]] == original and history[current["dense"]] == new_question
    response = step("generation", question=new_question)
    assert response.is_success
    work = response.json()["work"]
    assert all(saved()[stage] != current[stage] for stage in ("dense", "context", "prompt", "validation"))
    previous_answer = client.get(f"{path}/steps/generation?preview=true").json()["result"]
    previous_context = client.get(f"{path}/steps/context/last-answer").json()["result"]
    assert previous_context["trace_id"] == previous_answer["trace_id"]
    paged_context = client.get(f"{path}/steps/context/last-answer?offset=1&limit=1").json()["result"]
    assert paged_context["rows"] == previous_context["rows"][1:2]
    assert paged_context["total"] == previous_context["total"]
    assert paged_context["attempt_id"] == previous_context["attempt_id"]
    assert client.get(f"{path}/steps/context/last-answer?offset=-1").status_code == 422

    def save_config(stage, config):
        response = client.put(f"{path}/steps/{stage}/config", json={"config": config, "revision": work["revision"]})
        assert response.is_success, response.text
        assert client.get(f"{path}/steps/{stage}/config").json()["config"]["op"] == config["op"]
        return response.json()

    work = save_config("context", {"op": "budget", "params": {"top_k": 1}})
    retained = client.get(f"{path}/steps/generation?preview=true").json()
    assert retained["previous_answer"] and retained["result"]["trace_id"] == previous_answer["trace_id"]
    assert client.get(f"{path}/steps/context/last-answer").json()["result"] == previous_context
    with monkeypatch.context() as patch:
        patch.setattr(StepExecution, "generation", fail_generation)
        validation = client.post(f"{path}/steps/validation/preview", json={
            "revision": work["revision"], "config": settings["validation"],
        })
    assert validation.is_success and validation.json()["question"] == new_question
    assert "status" in validation.json()["summary"]
    assert client.get(path).json() == work
    work = save_config("prompt", {
        "op": "custom", "params": {"system": "근거를 확인하세요.", "user_template": "{question}\n\n{context}"},
    })
    response = step("generation", question=new_question)
    assert response.is_success, response.text
    result = client.get(f"{path}/steps/generation?preview=true").json()["result"]
    trace = client.get(f"/api/traces/{result['trace_id']}").json()
    names = [stage["stage_name"] for stage in trace]
    assert names[0] == "rag_pipeline"
    assert names.index("query_processing") < names.index("query_embedding") < names.index("dense_retrieval")
    assert {"bm25_retrieval", "rrf_fusion", "mmr"} <= set(names)
    ordered = ["context_assembly", "prompt_construction", "llm_generation", "citation_validation"]
    assert [names.index(name) for name in ordered] == sorted(names.index(name) for name in ordered)

    def trace_data(name, side):
        reference = next(row for row in trace if row["stage_name"] == name)[f"{side}_reference"]
        if "inline" in reference:
            return reference["inline"]
        return client.get("/api/artifacts/item", params={"path": reference["artifact"]}).json()["data"]

    assert trace_data("query_processing", "input")["question"] == new_question
    assert len(trace_data("context_assembly", "output")["included"]) == 1
    messages = trace_data("prompt_construction", "output")["messages"]
    assert messages[0]["content"] == "근거를 확인하세요." and new_question in messages[1]["content"]
    assert trace_data("llm_generation", "input")["messages"] == messages
    assert "status" in trace_data("citation_validation", "output")
    db.execute(update(WorkOutput).where(WorkOutput.attempt_id == result["attempt_id"]).values(
        summary={**result["summary"], "answer": ""}))
    retained = client.get(f"{path}/steps/generation?preview=true").json()
    assert retained["empty_answer"] and retained["previous_answer"]
    assert retained["result"]["attempt_id"] == previous_answer["attempt_id"]


def test_hands_on_work_uses_saved_outputs_and_freezes_comparison_baseline(lab_env):
    from app.api.auth import current_owner
    from app.api.main import app

    client = TestClient(app)
    root = "/api/rag-work"
    spec = client.get(f"{root}/catalog").json()
    settings = {item["key"]: item["config"] for item in spec["workflow"]}
    settings["bm25"]["step"]["params"]["tokenizer"] = "whitespace"
    created = client.post(root, json={"source_file": "sample_manual.pdf", "question": "무선 LAN 설정"})
    assert created.is_success, created.text
    work = created.json()
    path = f"{root}/{work['work_id']}"
    assert work["ready"] == ["parse"]
    assert client.post(f"{path}/steps/chunking", json={"revision": 0, "config": settings["chunking"]}).status_code == 409

    def execute(work, stage, config=None):
        url = f"{root}/{work['work_id']}/steps/{stage}"
        res = client.post(url, json={"revision": work["revision"], "config": settings[stage] if config is None else config})
        assert res.is_success, res.text
        return res.json()

    for stage in settings:
        work = execute(work, stage)["work"]
    assert work["next_stage"] is None
    pdf = client.get(f"{path}/steps/parse?preview=true&pdf_page=3").json()["result"]
    assert pdf["pdf"]["page"] == 3 and pdf["pdf"]["artifact_row"] == 3
    assert pdf["rows"][0]["pdf_page"] == 3 and "TS-05" in pdf["rows"][0]["text"]
    parse_trace = pdf["trace_id"]
    parse_artifact = pdf["summary"]["artifact"]
    assert client.get(f"/api/traces/{parse_trace}").status_code == 200
    assert client.get("/api/artifacts/item", params={"path": parse_artifact}).status_code == 200
    image = client.get(f"{path}/pages/3/image")
    assert image.headers["content-type"] == "image/png" and image.content.startswith(b"\x89PNG")
    assert client.get(f"{path}/pages/99/image").status_code == 404

    chunking_url = f"{path}/steps/chunking?preview=true&pdf_page=3"
    chunking = client.get(chunking_url).json()["result"]
    assert chunking["pdf"]["page_end"] > chunking["pdf"]["page_start"]
    assert chunking["pdf"]["source_text"] == pdf["pdf"]["text"]
    assert "TS-05" in chunking["pdf"]["text"] and all(3 in row["pdf_pages"] for row in chunking["rows"])

    vectors = client.get(f"{path}/steps/embed?preview=true&limit=2").json()["result"]
    assert vectors["total"] >= 2 and len(vectors["rows"]) == len(vectors["similarity"]) == 2
    assert vectors["rows"][0]["chunk"]["pdf_pages"] and vectors["rows"][0]["search_text"]
    assert abs(vectors["similarity"][0][0] - 1) < 1e-5
    for stage in ("dense", "bm25", "fusion", "rerank", "context", "prompt"):
        data = client.get(f"{path}/steps/{stage}").json()["result"]
        assert data["total"] > 0, data
    validation = client.get(f"{path}/steps/validation").json()["result"]
    assert validation["summary"]["answer"]

    clone = client.post(f"{path}/comparison", json={"revision": work["revision"]})
    assert clone.is_success, clone.text
    other = clone.json()
    other_path = f"{root}/{other['work_id']}"
    assert other["question"] == work["question"] and other["source_file"] == work["source_file"]
    assert client.get(f"{other_path}/steps/query_embedding").json()["matches_baseline"]

    config = {"prefix": "SSID 토너 ", "use_model_prefix": False, "suffix": ""}
    saved = client.post("/api/stage-settings", json={"stage": "query_embedding", "name": "접두어", "config": config})
    assert saved.is_success, saved.text
    planned = client.get(f"{other_path}/steps/query_embedding").json()["invalidates"]
    execution = execute(other, "query_embedding", saved.json()["config"])
    assert planned == execution["invalidated"]
    assert set(execution["invalidated"]) == {"dense", "fusion", "rerank", "context", "prompt", "generation", "validation"}
    other = execution["work"]
    assert "bm25" in other["completed"]
    vectors = client.get(f"{other_path}/steps/query_embedding?limit=50").json()
    left = client.get(f"{path}/steps/query_embedding?limit=50").json()["result"]
    assert vectors["baseline"]["attempt_id"] == left["attempt_id"]
    assert vectors["baseline"]["rows"] != vectors["result"]["rows"]
    assert client.post(f"{other_path}/steps/query_embedding", json={"revision": 0, "config": config}).status_code == 409

    for stage in execution["invalidated"]:
        other = execute(other, stage)["work"]
    result = client.get(f"{other_path}/steps/validation").json()
    assert result["baseline"]["summary"]["answer"] == validation["summary"]["answer"]
    assert result["result"]["summary"]["answer"]
    assert client.get(f"{path}/steps/validation").json()["result"]["attempt_id"] == validation["attempt_id"]

    first = client.post(f"{path}/mcp-snapshots", json={"revision": work["revision"]}).json()
    long_prompt = "두 번째 고정 프롬프트" + "a" * 9000 + "끝"
    prompt_config = {"op": "custom", "params": {"system": long_prompt, "user_template": "{context}\n{question}"}}
    other = execute(other, "prompt", prompt_config)["work"]
    second = client.post(f"{other_path}/mcp-snapshots", json={"revision": other["revision"]}).json()
    from app.mcp.snapshots import read_stage
    first_page = read_stage(second["snapshot_id"], "prompt", 0, 1)["rows"][0]
    last_page = read_stage(second["snapshot_id"], "prompt", 0, 1, first_page["next_char_offset"])["rows"][0]
    assert first_page["content"] + last_page["content"] == long_prompt
    assert last_page["next_char_offset"] is None
    prompts = f"{root}/mcp/prompts"
    selection = {"snapshot_ids": [first["snapshot_id"], second["snapshot_id"], first["snapshot_id"]]}
    copied = client.post(prompts, json=selection)
    assert copied.is_success, copied.text
    assert copied.headers["Cache-Control"] == "private, no-store"
    text = copied.json()["text"]
    first_heading = f"## {first['name']} · 현재 결과 · 버전 {first['revision']}\n"
    second_heading = f"## {second['name']} · 현재 결과 · 버전 {second['revision']}\n"
    assert text.startswith(first_heading) and text.count(first_heading) == 1
    blocks = text.split(f"\n\n---\n\n{second_heading}")
    assert len(blocks) == 2 and "두 번째 고정 프롬프트" in blocks[1]
    for block, pin in zip(blocks, (first, second)):
        saved = client.get(f"{root}/{pin['work_id']}/steps/prompt").json()["result"]["rows"]
        assert all(message["content"] in block for message in saved)

    app.dependency_overrides[current_owner] = lambda: "another-member"
    try:
        assert {work["work_id"] for work in client.get(root).json()} >= {path.rsplit('/', 1)[-1], other_path.rsplit('/', 1)[-1]}
        viewed = client.get(path).json()
        assert viewed["can_edit"] is False and viewed["created_by"] == "local"
        assert client.get(f"{other_path}/steps/validation").status_code == 200
        assert client.get(f"{path}/pages/3/image").status_code == 200
        assert client.post(prompts, json=selection).status_code == 404
        assert client.get(f"/api/traces/{parse_trace}").status_code == 200
        assert parse_trace in {row["trace_id"] for row in client.get("/api/traces").json()}
        assert client.get("/api/artifacts/item", params={"path": parse_artifact}).status_code == 200
        assert client.get("/api/artifacts/download", params={"path": parse_artifact}).status_code == 200
        assert parse_artifact in {row["path"] for row in client.get("/api/artifacts?category=parsed").json()}
        settings = client.get(f"{path}/steps/query/config").json()
        assert client.put(f"{path}/steps/query/config", json=settings).status_code == 404
        assert client.post(f"{path}/steps/parse/start", json={"revision": viewed["revision"], "config": {"op": "pymupdf"}}).status_code == 404
        copied = client.post(f"{path}/comparison", json={"revision": viewed["revision"]})
        assert copied.is_success, copied.text
        assert copied.json()["created_by"] == "another-member" and copied.json()["comparison"]["work_id"] == viewed["work_id"]
        copied_work = copied.json()
        copied_path = f"{root}/{copied_work['work_id']}"
        executed = client.post(f"{copied_path}/steps/bm25", json={"revision": copied_work["revision"],
            "config": {"step": {"op": "bm25", "params": {"top_k": 1, "tokenizer": "whitespace"}}}})
        assert executed.is_success, executed.text
        search = client.get(f"{copied_path}/steps/bm25").json()["result"]
        saved_search = client.get("/api/data/versions/search/result", params={"kind": "work", "record_id": search["attempt_id"]})
        assert saved_search.is_success and saved_search.json()["pdf_sources"]
    finally:
        app.dependency_overrides.pop(current_owner)


def test_stage_job_persists_completion_and_failure(lab_env):
    from app.api.main import app
    from app.storage import db
    from app.workers import queue
    from app.workers.worker import run_next

    client = TestClient(app)
    path = "/api/rag-work"
    steps = {item["key"]: item["config"] for item in client.get(f"{path}/catalog").json()["workflow"]}
    work = client.post(path, json={"source_file": "sample_manual.pdf", "question": "사용 방법"}).json()
    path = f"{path}/{work['work_id']}"
    queued = client.post(f"{path}/steps/parse/start", json={"revision": 0, "config": steps["parse"]},
                         headers={"X-OpenAI-Api-Key": "fixture-key"})
    assert queued.status_code == 202
    job_id = queued.json()["job_id"]
    assert client.get(path).json()["job"]["status"] == "queued"
    credential = db.scalar(select(Job.credential).where(Job.job_id == job_id))
    assert credential and "fixture-key" not in credential and credential not in client.get(path).text
    with queue.claim(kinds=(queue.WORK_STEP,)) as claimed:  # 맡은 프로세스가 실행 전에 사라진 작업
        assert claimed["job_id"] == job_id
    assert run_next("steps")
    work = client.get(path).json()
    assert work["job"]["job_id"] == queued.json()["job_id"]
    assert work["job"]["status"] == "done" and work["job"]["progress"]["completed"] == 1
    assert db.scalar(select(Job.credential).where(Job.job_id == job_id)) is None
    assert work["completed"] == ["parse"] and work["revision"] == 1
    comparison = client.post(f"{path}/comparison", json={"revision": 1})
    assert comparison.is_success and comparison.json()["completed"] == ["parse"]
    failed = client.post(f"{path}/steps/chunking/start", json={"revision": 1, "config": {"levels": []}})
    assert failed.status_code == 202
    assert run_next("steps")
    work = client.get(path).json()
    assert work["job"]["status"] == "failed" and work["job"]["error"]
    assert work["completed"] == ["parse"] and work["revision"] == 1


def test_work_overview_reads_outputs_and_job_from_one_snapshot(lab_env, monkeypatch):
    import threading

    from app.api.main import app
    from app.experiments.workbench import records
    from app.workers.worker import run_next

    client = TestClient(app)
    path = "/api/rag-work"
    steps = {item["key"]: item["config"] for item in client.get(f"{path}/catalog").json()["workflow"]}
    work = client.post(path, json={"source_file": "sample_manual.pdf", "question": "사용 방법"}).json()
    path = f"{path}/{work['work_id']}"
    assert client.post(f"{path}/steps/parse/start", json={"revision": 0, "config": steps["parse"]}).status_code == 202
    latest_for_work = records.queue.latest_for_work

    def finish_then_read(work_id):
        # 작업 행을 읽은 직후 워커가 단계 결과와 작업 완료를 커밋하는 순간을 재현한다
        worker = threading.Thread(target=run_next, args=("steps",))
        worker.start()
        worker.join(timeout=60)
        assert not worker.is_alive(), "worker did not finish"
        return latest_for_work(work_id)

    monkeypatch.setattr(records.queue, "latest_for_work", finish_then_read)
    seen = client.get(path).json()
    assert (seen["job"]["status"] == "done") == ("parse" in seen["completed"]), seen
    monkeypatch.undo()
    done = client.get(path).json()
    assert done["job"]["status"] == "done" and done["completed"] == ["parse"]


def test_cancel_queued_and_running_jobs_without_replacing_results(lab_env, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from app.api.main import app
    from app.core.parsing import pymupdf_parser
    from app.experiments.workbench import jobs, records, steps

    client = TestClient(app)
    root = "/api/rag-work"
    config = next(item["config"] for item in records.catalog()["workflow"] if item["key"] == "parse")
    work = client.post(root, json={"source_file": "sample_manual.pdf", "question": "용지 걸림"}).json()
    work_id = work["work_id"]
    path = f"{root}/{work_id}"
    first = client.post(f"{path}/steps/parse/start", json={"revision": 0, "config": config}).json()
    assert jobs.run_job(first["job_id"])
    assert client.get(path).json()["job"]["status"] == "done"
    assert client.post(f"{path}/jobs/{first['job_id']}/cancel").json()["status"] == "done"
    saved = client.get(f"{path}/steps/parse").json()["result"]["attempt_id"]

    changed = {**config, "params": {**config["params"], "strip_breadcrumb": False}}
    request = steps.StepRequest(revision=1, config=changed)
    queued = jobs.start_job(work_id, "local", "parse", request)
    response = client.post(f"{path}/jobs/{queued['job_id']}/cancel")
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    assert not jobs.run_job(queued["job_id"])

    entered, resume = Event(), Event()
    visited = []
    parse_page = pymupdf_parser.parse_page

    def hold_page(*args, **kwargs):
        visited.append(args[1])
        entered.set()
        assert resume.wait(5)
        return parse_page(*args, **kwargs)

    monkeypatch.setattr(pymupdf_parser, "parse_page", hold_page)
    job = jobs.start_job(work_id, "local", "parse", request)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(jobs.run_job, job["job_id"])
        try:
            assert entered.wait(5)
            response = client.post(f"{path}/jobs/{job['job_id']}/cancel")
            assert response.status_code == 200
            assert response.json()["status"] == "running" and response.json()["cancel_requested"] == 1
            assert client.post(f"{path}/steps/parse/start", json=request.model_dump()).status_code == 409
        finally:
            resume.set()
        future.result(timeout=5)

    work = client.get(path).json()
    assert work["job"]["status"] == "cancelled" and not work["job"]["error"]
    assert work["revision"] == 1 and work["completed"] == ["parse"]
    assert client.get(f"{path}/steps/parse").json()["result"]["attempt_id"] == saved
    assert visited == [0]
    response = client.post(f"{path}/steps/parse/start", json=request.model_dump())
    assert response.status_code == 202 and jobs.run_job(response.json()["job_id"])
    assert client.get(path).json()["job"]["status"] == "done"
