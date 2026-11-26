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

    @app.post("/test-only/team-history-fixture")
    def team_history_fixture():
        from app.experiments.workbench import records, steps
        from app.storage import team_members
        owner = "alice@example.test"
        team_members.rename(owner, "공용 이력 작성자")
        work = records.create(records.WorkRequest(source_file="sample_manual.pdf", name="팀원 결과 열기 연습"), owner)
        saved = records.get_record(work["work_id"], owner)
        return steps.run(work["work_id"], owner, "parse", steps.StepRequest(revision=0, config=saved["state"]["configs"]["parse"]), None)["work"]

    @app.post("/test-only/transit-fixture")
    def transit_fixture():
        """합성 테스트 DB에만 노선도 운행 예시를 만든다."""
        from datetime import timedelta
        from app.config import PipelineConfig
        from app.observability.tracer import new_id
        from app.pipeline.offline import build_index
        from app.pipeline.online import run_query
        from app.schemas.models import utcnow
        from app.storage import db
        from app.storage.models import AgentSubmission, Experiment, Job
        from app.experiments.workbench import records
        cfg = PipelineConfig.model_validate(json.loads((Path(os.environ["E2E_DIR"]) / "config.json").read_text()))
        index = build_index(cfg, created_by="local").index_version
        now, submission_id = utcnow(), new_id("sub")
        db.add(AgentSubmission(submission_id=submission_id, work_id="transit_fixture", work_name="Luna 교정 데이터 v2",
            revision=0, index_version=index, commit_sha="a" * 40, config_hash=cfg.config_hash(), config=cfg.model_dump(),
            endpoint="https://e2e-agent.example.net", activated_at=now.isoformat(), activated_by="local"))
        for question in ("용지 걸림 해결 방법", "토너 교체 방법"):
            run_query(question, cfg, index, created_by="submission:" + submission_id, shared_submission=True)
        for hours, stage, message in ((2, "embedding", "OpenAI API 키가 설정되지 않았습니다."),
                                      (25, "pdf", "문서 읽기 프로세스가 중단됐어요.")):
            date = (now - timedelta(hours=hours)).isoformat()
            db.add(Job(job_id=new_id("job"), kind="build_index", owner="bob@example.test", stage=stage,
                payload={}, progress={}, status="failed", error=message, created_at=date, updated_at=date))
        db.add(Experiment(experiment_id=new_id("exp"), name="조각 크기 비교", owner="local", created_at=now.isoformat(),
            config_yaml=cfg.to_yaml(), pipeline_config_hash=cfg.config_hash(), status="done", summary={"hit@5": .85}))
        retry_work = records.create(records.WorkRequest(source_file="sample_manual.pdf"), "local")
        parse_config = next(stage["config"] for stage in records.catalog()["workflow"] if stage["key"] == "parse")
        date = (now - timedelta(hours=1)).isoformat()
        db.add(Job(job_id=new_id("job"), kind="work_step", owner="local", work_id=retry_work["work_id"], stage="parse",
            payload={"revision": 0, "config": parse_config}, progress={}, status="failed",
            error="문서 읽기를 마치지 못했어요.", created_at=date, updated_at=date))
        return {"submission_id": submission_id, "retry_work_id": retry_work["work_id"]}

    from app.api.deps import Owner

    @app.post('/test-only/review-scale')
    def review_scale(owner: Owner):
        """Operational-sized history in the isolated E2E DB, with real saved inputs."""
        from datetime import timedelta
        from sqlalchemy import select
        from app.storage import db,team_members
        from app.storage.models import RagWork,WorkOutput,Run,StageTrace,Job
        from app.storage.artifacts import write_json
        from app.experiments.workbench import records,steps
        from app.schemas.models import utcnow
        from app.pipeline import stages
        from app.observability.tracer import new_id
        from app.config import PipelineConfig
        team_members.rename(owner,'운영규모 작성자')
        team_members.rename('scale-team','규모 문서 작성자')
        cfg=PipelineConfig.model_validate(json.loads((Path(os.environ['E2E_DIR'])/'config.json').read_text()))
        from app.pipeline.offline import build_index
        learning_index=build_index(cfg,created_by=owner).index_version
        saved=records.create(records.WorkRequest(source_files=['sample_manual.pdf','second_manual.pdf'],name='규모 검증 작업'),'scale-team')
        # Generate real input once, then duplicate metadata rather than re-parsing 70 times.
        parse=steps.run(saved['work_id'],'scale-team','parse',steps.StepRequest(revision=0,config=cfg.parse.model_dump()),None)['work']
        output=db.row(select(WorkOutput).where(WorkOutput.attempt_id==records.get_record(saved['work_id'],'scale-team')['state']['outputs']['parse']))
        now=utcnow()
        with db.transaction() as session:
            for i in range(70):
                stamp=(now-timedelta(minutes=i)).isoformat()
                session.add(WorkOutput(attempt_id=new_id('scale-parse'),work_id=saved['work_id'],stage='parse',config=output['config'],summary=output['summary'],payload=output['payload'],trace_id=None,inputs={},started_at=stamp,completed_at=stamp))
            for i in range(320):
                run_id,trace_id=new_id('run'),new_id('tr')
                stamp=(now-timedelta(seconds=i)).isoformat()
                path=f'runs/{run_id}.json' if i<16 else None
                if path:write_json(path,{'question':f'규모 질문 {i}: 토너를 어떻게 바꾸나요?','generation':{'answer':'토너를 교체해요'}})
                session.add(Run(run_id=run_id,trace_id=trace_id,question=f'규모 질문 {i}: 토너를 어떻게 바꾸나요?',created_at=stamp,created_by=owner,status='ok',total_ms=120,result_path=path))
                for name,content in [('llm_generation',{'answer':'토너 카트리지를 바꿔요 [C1]'}),('citation_validation',{'status':'valid','citations':[{'source_file':'sample_manual.pdf','pdf_page':5}]})]:
                    session.add(StageTrace(stage_id=new_id('st'),trace_id=trace_id,run_id=run_id,stage_name=name,stage_type='online',seq=1,start_time=stamp,status='ok',duration_ms=60,output_reference={'inline':content}))
            stamp=now.isoformat(); job_id=new_id('job')
            session.add(Job(job_id=job_id,kind='build_index',owner=owner,status='failed',payload={},progress={},error='키를 확인해 주세요.',created_at=stamp,updated_at=stamp))
        # A second work makes nickname and source_files search meaningful.
        own=records.create(records.WorkRequest(source_files=['sample_manual.pdf','second_manual.pdf'],name='규모 검증 내 작업'),owner)
        return {'work_id':saved['work_id'],'own_work':own['work_id'],'failed_job':job_id,'runs':320,'learning_index':learning_index}
