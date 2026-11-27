"""`python -m lab` — the experiment interface for Claude Code and Codex.

    python -m lab run --config configs/baseline.yaml --dataset golden_500_dev_20261125 \\
        --title "bm25 k1=1.2" --hypothesis "..." --set retrieval.search.retrievers.bm25.params.k1=1.2
    python -m lab push records/rec_…
    python -m lab list --dataset golden_500_dev_20261125
    python -m lab compare rec_A rec_B

Output is JSON on stdout (progress goes to stderr) so an agent can read results directly.
See docs/agent-platform.md and AGENTS.md.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

DEFAULT_OUT = None  # <repo>/records
HEADLINE = ("hit@1", "hit@5", "hit@10", "mrr@10", "recall@10", "page_ndcg@10", "context_page_hit_rate",
            "context_evidence_complete_rate", "citation_valid_rate", "unsupported_answer_rate",
            "abstention_on_answerable_rate", "latency_p50_ms", "cost_avg_usd", "n_questions", "n_errors")


def emit(value: Any) -> None:
    json.dump(value, sys.stdout, ensure_ascii=False, indent=2, default=str)
    sys.stdout.write("\n")


def progress(message: str) -> None:
    print("·", message, file=sys.stderr, flush=True)


def headline(metrics: dict[str, Any]) -> dict[str, Any]:
    return {k: metrics[k] for k in HEADLINE if metrics.get(k) is not None}


def _config(args: argparse.Namespace):
    from app.config import PipelineConfig
    from app.pipeline.presets import apply_quick
    from scripts.run_experiment import apply_override
    data = PipelineConfig.from_yaml(args.config).model_dump()
    for override in args.set:
        apply_override(data, override)
    data["name"] = args.title[:60]
    cfg = apply_quick(PipelineConfig.model_validate(data), method=args.method, top_k=args.top_k, rerank=args.rerank)
    if args.no_cache:
        cfg.cache.enabled = False
    return cfg


def dataset_path(value: str) -> Path:
    """Accept a path, a shared question asset ID, or a dataset name in a committed replay."""
    from app.config import ROOT
    from app.evaluation.dataset import eval_dir
    candidate = Path(value)
    if candidate.is_file():return candidate
    legacy = eval_dir() / f'{value}.jsonl'
    if legacy.is_file():return legacy
    direct = ROOT / 'experiment-data/question' / f'{value}.jsonl'
    if direct.is_file():return direct
    matches = []
    for path in (ROOT / 'experiment-data/replay').glob('*.replay.json'):
        try:
            replay = json.loads(path.read_text())
            meta = replay['metadata']
            if (meta.get('dataset') or {}).get('name') == value and replay.get('question'):
                from app.replays.assets import ref_path
                matches.append((meta.get('created_at',''),ref_path(ROOT,replay['question'])))
        except (ValueError,KeyError):
            continue
    if matches:
        result = max(matches,key=lambda pair:pair[0])[1]
        if result.is_file():return result
    raise ValueError(f'질문셋을 찾을 수 없습니다: {value}. experiment-data/question/ 파일 경로 또는 ID를 지정하세요.')

def cmd_run(args: argparse.Namespace) -> None:
    from app.config import PipelineConfig
    from app.evaluation.dataset import eval_dir
    from app.experiments.runner import create_experiment, run_experiment
    from app.records.export import code_state, export_experiment
    from app.records.files import load_manifest

    if args.server or (args.replay and str(args.replay).endswith(".replay.json")) or (os.getenv("RAG_LAB_URL") and not args.local):
        return cmd_run_server(args)

    source: dict[str, Any] = {}
    if args.replay:
        original = Path(args.replay)
        manifest = load_manifest(original)
        if not manifest.runnable:
            raise SystemExit("이 기록에는 config.yaml 과 dataset.jsonl 이 없어 다시 실행할 수 없습니다.")
        from app.storage import input_blobs
        for file in (original / "inputs").glob("*.json"):
            input_blobs.put(file.read_text(encoding="utf-8"))
        cfg = PipelineConfig.from_yaml(original / "config.yaml")
        if cfg.config_hash() != manifest.config_hash:
            raise SystemExit(f"config.yaml 의 해시가 기록과 다릅니다 ({cfg.config_hash()} ≠ {manifest.config_hash}).")
        dataset_name, dataset_file = manifest.dataset.name, original / "dataset.jsonl"
        title = args.title or f"재현: {manifest.title}"
        generate, repeats = manifest.generate, manifest.repeats
        parent, hypothesis = manifest.parent, manifest.hypothesis
        source = {"reproduction_of": manifest.record_id}
    else:
        if not (args.config and args.dataset and args.title):
            raise SystemExit("--config, --dataset, --title 이 필요합니다 (또는 --replay 기록경로).")
        cfg = _config(args)
        dataset_file = dataset_path(args.dataset)
        if not dataset_file.exists():
            raise SystemExit(f"데이터셋을 찾을 수 없습니다: {args.dataset}")
        dataset_name = dataset_file.stem
        title, generate, repeats = args.title, not args.no_generate, args.repeats
        parent, hypothesis = args.parent, args.hypothesis
    from app.config import ROOT
    modern = not args.replay and (not args.out or Path(args.out).name != 'records')
    out = (ROOT / 'artifacts' / 'executions') if modern else Path(args.out) if args.out else ROOT / 'artifacts' / 'executions'
    code = code_state()
    if code[0]["dirty"] and args.require_clean:
        raise SystemExit("커밋하지 않은 코드 변경이 있습니다 (--require-clean).")
    owner = os.getenv("LAB_OWNER", "local")
    exp_id = create_experiment(title[:200], owner, cfg, dataset_name, hypothesis=hypothesis or "", repeats=repeats,
                               generate=generate, dataset_path=dataset_file)
    progress(f"experiment {exp_id}")
    run_experiment(exp_id, progress=progress, openai_api_key=os.getenv("OPENAI_API_KEY") or None)
    notes = Path(args.notes).read_text(encoding="utf-8") if getattr(args, "notes", None) else None
    manifest = export_experiment(
        exp_id, out,
        title=title, hypothesis=hypothesis or "", parent=parent, code=code, author=owner, source=source,
        notes_md=notes, dataset_file=dataset_file)
    path = out / manifest.record_id
    if modern:
        from app.replays.export import from_record
        shared = from_record(path, Path(args.out) if args.out else ROOT, parent=parent)
        shared_path = (Path(args.out) if args.out else ROOT) / shared['path']
        emit({'replay_id':shared['id'], 'path':str(shared_path), 'metrics':headline(manifest.metrics),
              'next':f'python -m lab push {shared_path}'})
        return
    emit({"record_id": manifest.record_id, "path": str(path), "config_hash": manifest.config_hash,
          "dataset": manifest.dataset.model_dump() if manifest.dataset else None,
          "code": manifest.code.model_dump(exclude_none=True), "metrics": headline(manifest.metrics),
          "next": f"python -m lab push {path}" if not args.replay else None})


def cmd_run_server(args: argparse.Namespace) -> None:
    from app.config import ROOT, PipelineConfig
    from app.evaluation.dataset import eval_dir
    from app.records.files import load_manifest
    from app.storage import input_blobs
    base_replay = None
    if args.replay and str(args.replay).endswith('.replay.json'):
        from app.replays.assets import ref_path, verify
        from app.replays.export import references
        original = Path(args.replay).resolve()
        root = original.parents[2]
        replay = json.loads(original.read_text())
        import hashlib
        if hashlib.sha256(original.read_bytes()).hexdigest() != original.name.removesuffix('.replay.json'):
            raise ValueError('replay ID와 내용이 다릅니다.')
        for name, ref in replay['files'].items():
            if name in ('config.yaml','dataset.jsonl') or name.startswith('inputs/'):
                verify(root,ref)
        meta = replay['metadata']
        cfg = PipelineConfig.model_validate(json.loads(ref_path(root,replay['files']['config.yaml']).read_text()))
        dataset, name = ref_path(root,replay['question']), meta['dataset']['name']
        title, parent = args.title or '재현: ' + meta['title'], original.name.removesuffix('.replay.json')
        generate, repeats, hypothesis = meta.get('generate',True), meta.get('repeats',1), meta.get('hypothesis','')
        base_replay = parent
        for file, ref in replay['files'].items():
            if file.startswith('inputs/'):
                input_blobs.put(ref_path(root,ref).read_text())
    elif args.replay:
        original = Path(args.replay)
        manifest = load_manifest(original)
        if not manifest.runnable:
            raise ValueError("설정과 데이터셋이 있는 평가 기록만 다시 실행할 수 있습니다.")
        for file in (original / "inputs").glob("*.json"):
            input_blobs.put(file.read_text(encoding="utf-8"))
        cfg = PipelineConfig.from_yaml(original / "config.yaml")
        dataset, name = original / "dataset.jsonl", manifest.dataset.name
        title, parent = args.title or f"재현: {manifest.title}", manifest.parent
        generate, repeats, hypothesis = manifest.generate, manifest.repeats, manifest.hypothesis
    else:
        if not (args.config and args.dataset and args.title):
            raise ValueError("--config, --dataset, --title 이 필요합니다.")
        cfg = _config(args)
        dataset = dataset_path(args.dataset)
        name, title, parent = dataset.stem, args.title, args.parent
        generate, repeats, hypothesis = not args.no_generate, args.repeats, args.hypothesis
    inputs = {}
    def collect(value):
        if isinstance(value, dict):
            if isinstance(value.get("content_ref"), dict):
                ref = value["content_ref"]
                inputs[ref["sha256"]] = input_blobs.get(ref)
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)
    collect(cfg.model_dump())
    body = {"config_yaml": cfg.to_yaml(), "dataset": name, "dataset_jsonl": dataset.read_text(encoding="utf-8"),
            "title": title, "hypothesis": hypothesis or "", "parent": parent, "generate": generate,
            "repeats": repeats, "require_clean": args.require_clean, "input_blobs": inputs,
            "notes": Path(args.notes).read_text(encoding="utf-8") if args.notes else None}
    if base_replay: body['replay'] = base_replay
    client = _client()
    job = client.run(body, os.getenv("OPENAI_API_KEY") or None)
    progress(f"서버 실험 {job['job_id']}")
    result = client.wait_run(job["job_id"], progress)
    path = client.download_run(job["job_id"], args.out or ROOT)
    emit({**result, "job_id": job["job_id"], "path": str(path), "metrics": headline(result["metrics"]),
          "next": f"python -m lab push {path}"})


def cmd_verify(args: argparse.Namespace) -> None:
    from app.records.files import verify
    if Path(args.path).name.endswith('.replay.json'):
        from app.replays.assets import verify as verify_asset
        from app.replays.export import references
        path = Path(args.path).resolve()
        replay = json.loads(path.read_text())
        for ref in references(replay): verify_asset(path.parents[2], ref)
        import hashlib
        rid = path.name.removesuffix('.replay.json')
        if hashlib.sha256(path.read_bytes()).hexdigest() != rid: raise ValueError('replay SHA-256 불일치')
        emit({'replay_id':rid,'ok':True,'assets':len(references(replay))})
        return
    manifest = verify(Path(args.path))
    emit({"record_id": manifest.record_id, "ok": True, "files": len(manifest.files), "runnable": manifest.runnable})


def _client():
    from app.records.client import LabClient
    return LabClient()


def cmd_push(args: argparse.Namespace) -> None:
    """Publish through Git; the worker also discovers it without CLI authentication."""
    from app.records.share import share
    result = share(Path(args.path), remote=args.remote, push=not args.no_push, allow_no_lfs=args.allow_no_lfs)
    if result["pushed"] and os.getenv("RAG_LAB_URL") and not args.no_sync:
        from app.records.client import LabError
        import httpx
        result['server'] = {'status':'pending', 'commit':result['commit']}
        try:
            client = _client()
            result['server']['url'] = f"{client.url}/records?id={result['record_id']}"
            synced = client.sync({key: result[key] for key in ("record_id", "branch", "commit")})
            result['server'].update(status='synced', added=result['record_id'] in synced['added'],
                problems=[p for p in synced['problems'] if p['record_id']==result['record_id']])
        except (LabError, httpx.HTTPError) as exc:
            result['server']['message'] = 'Git push 완료. 서버 Worker가 원격 커밋을 주기적으로 확인합니다.'
            progress(f'즉시 동기화 대기: {exc}')
    emit(result)


def cmd_login(args: argparse.Namespace) -> None:
    import time
    import webbrowser
    from app.config import ROOT
    from app.records.browser_session import save
    from app.records.client import LabClient
    client = LabClient(session_file="")
    session = client._call('GET','/session')
    if not session.get('google_enabled'):
        emit({'connected':True,'authentication_required':False})
        return
    pending = client._call('POST','/auth/cli/start',json={})
    progress(f"브라우저에서 코드 {pending['user_code']}를 확인하고 CLI 연결을 승인하세요.")
    progress(pending['verification_url'])
    webbrowser.open(pending['verification_url'])
    deadline = time.monotonic()+min(pending['expires_in'],300)
    while time.monotonic()<deadline:
        result = client._call('POST','/auth/cli/poll',json={'device_secret':pending['device_secret']})
        if result['status']=='approved':
            path = save(ROOT/'artifacts'/'lab-browser-session.json',client.url,result['cookie_value'])
            emit({'session_file':str(path),'connected_as':result['owner'],
                'next':f'export RAG_LAB_SESSION_FILE={path}',
                'expires':'기존 Google 브라우저 세션 만료 시 함께 만료됩니다.'})
            return
        time.sleep(max(1,min(pending.get('interval',2),5)))
    raise ValueError('브라우저 연결 승인이 만료되었습니다. python -m lab login으로 다시 연결하세요.')


def cmd_sync(args: argparse.Namespace) -> None:
    emit(_client().sync())


def cmd_list(args: argparse.Namespace) -> None:
    result = _client().list(dataset=args.dataset, owner=args.owner, q=args.query,
                            pinned=args.pinned, limit=args.limit)
    emit({"total": result["total"], "records": [
        {k: r[k] for k in ("record_id", "title", "owner", "shared_by", "created_at", "dataset_name", "config_hash",
                           "reproduction", "pinned_at", "parent")} | {"metrics": headline(r["metrics"] or {})}
        for r in result["records"]]})


def cmd_show(args: argparse.Namespace) -> None:
    record = _client().show(args.record_id)
    if not args.full:
        record["metrics"] = headline(record["metrics"] or {})
        record["files"] = {p: {"bytes": f["bytes"], "rows": f.get("rows")} for p, f in record["manifest"]["files"].items()}
        record.pop("manifest")
    emit(record)


def cmd_compare(args: argparse.Namespace) -> None:
    result = _client().compare(args.a, args.b)
    if not args.full:
        result["metrics"] = {k: v for k, v in result["metrics"].items() if k in HEADLINE}
        result["questions"]["changes"] = result["questions"]["changes"][:args.limit]
    emit(result)


def cmd_rows(args: argparse.Namespace) -> None:
    emit(_client().rows(args.record_id, args.path, args.offset, args.limit))


def cmd_reproduce(args: argparse.Namespace) -> None:
    emit(_client().reproduce(args.record_id, args.tolerance, os.getenv("OPENAI_API_KEY") or None))


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m lab", description="Brother RAG Lab 실험 기록 CLI")
    sub = ap.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="파이프라인을 실행하고 실험 기록을 만든다")
    run.add_argument("--config")
    run.add_argument("--dataset", help="data/eval 의 데이터셋 이름 또는 .jsonl 경로")
    run.add_argument("--title")
    run.add_argument("--hypothesis", default="")
    run.add_argument("--parent", help="기준 기록 ID")
    run.add_argument("--set", action="append", default=[], help="설정 덮어쓰기 (scripts/run_experiment.py 와 같은 경로)")
    run.add_argument("--method", choices=("dense", "bm25", "hybrid"))
    run.add_argument("--top-k", type=int)
    run.add_argument("--rerank", action=argparse.BooleanOptionalAction)
    run.add_argument("--repeats", type=int, default=1)
    run.add_argument("--no-generate", action="store_true", help="검색까지만 실행 (LLM 비용 없음)")
    run.add_argument("--no-cache", action="store_true")
    run.add_argument("--notes", help="기록에 넣을 notes.md 파일")
    run.add_argument("--replay", help="이 기록의 설정·데이터셋으로 다시 실행")
    run.add_argument("--require-clean", action="store_true", help="커밋하지 않은 코드 변경이 있으면 중단")
    run.add_argument("--out", default=DEFAULT_OUT)
    location = run.add_mutually_exclusive_group()
    location.add_argument("--server", action="store_true", help="서버 API 로 전체 실험 실행 (RAG_LAB_URL 설정 시 기본)")
    location.add_argument("--local", action="store_true", help="현재 환경에서 실행")
    run.set_defaults(func=cmd_run)

    verify = sub.add_parser("verify", help="기록 파일 검사")
    verify.add_argument("path")
    verify.set_defaults(func=cmd_verify)

    push = sub.add_parser("push", help="기록을 git 에 커밋하고 push 한 뒤 서버에 동기화 요청")
    push.add_argument("path")
    push.add_argument("--remote", default="origin")
    push.add_argument("--no-push", action="store_true", help="커밋만 하고 push 하지 않음")
    push.add_argument("--no-sync", action="store_true", help="서버 동기화 요청을 하지 않음")
    push.add_argument("--allow-no-lfs", action="store_true", help="git-lfs 없이 색인 파일을 일반 파일로 커밋")
    push.set_defaults(func=cmd_push)

    login = sub.add_parser("login", help="로그인한 브라우저의 짧은 Google 세션을 CLI에 연결")
    login.set_defaults(func=cmd_login)

    sync = sub.add_parser("sync", help="서버가 저장소의 새 기록을 읽게 한다")
    sync.set_defaults(func=cmd_sync)

    lst = sub.add_parser("list", help="서버의 기록 목록")
    lst.add_argument("--dataset")
    lst.add_argument("--owner")
    lst.add_argument("--query", default="")
    lst.add_argument("--pinned", action=argparse.BooleanOptionalAction, default=None)
    lst.add_argument("--limit", type=int, default=20)
    lst.set_defaults(func=cmd_list)

    show = sub.add_parser("show", help="기록 상세")
    show.add_argument("record_id")
    show.add_argument("--full", action="store_true")
    show.set_defaults(func=cmd_show)

    cmp = sub.add_parser("compare", help="두 기록 비교")
    cmp.add_argument("a")
    cmp.add_argument("b")
    cmp.add_argument("--full", action="store_true")
    cmp.add_argument("--limit", type=int, default=30)
    cmp.set_defaults(func=cmd_compare)

    rows = sub.add_parser("rows", help="기록의 JSONL 파일 행 조회 (results.jsonl, stages/<단계>.jsonl …)")
    rows.add_argument("record_id")
    rows.add_argument("path")
    rows.add_argument("--offset", type=int, default=0)
    rows.add_argument("--limit", type=int, default=20)
    rows.set_defaults(func=cmd_rows)

    rep = sub.add_parser("reproduce", help="서버에 재현 요청")
    rep.add_argument("record_id")
    rep.add_argument("--tolerance", type=float)
    rep.set_defaults(func=cmd_reproduce)

    return ap


def main(argv: list[str] | None = None) -> None:
    args = parser().parse_args(argv)
    try:
        args.func(args)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: one JSON error line for the agent
        from app.records.client import LabError
        from app.records.share import ShareError
        if isinstance(exc, (LabError, ShareError, ValueError, FileNotFoundError, FileExistsError)):
            emit({"error": str(exc)})
            raise SystemExit(1) from None
        raise
