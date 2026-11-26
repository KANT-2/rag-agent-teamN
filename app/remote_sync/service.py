"""Preflight, atomic result installation, ownership, provenance and guarded deletion."""
from __future__ import annotations

import uuid
import os
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.exc import NoResultFound

from app.config import get_settings, git_commit_sha
from app.core.parsing.pymupdf_parser import file_sha256
from app.errors import Conflict
from app.remote_sync.bundle import (Collector, embedding_info, get_record, objects, primary, read_bundle, strings,
                                    validate_array)
from app.remote_sync.schema import (FORMAT_VERSION, KINDS, STAGES, Embedding, Manifest, canonical, content_hashes,
                                    json_loads, pipeline_yaml)
from app.schemas.models import Chunk, utcnow
from app.storage import db
from app.storage.models import (Artifact, EvalResult, Experiment, ExperimentNote, ImportItem, IndexVersionRecord,
    InputBlob, Job, LabRun, NoteRevision, RagWork, RemoteImport, Run, StageTrace, WorkOutput, WorkTrace)
from app.workers import queue


def new_id(prefix="im"):
    return f"{prefix}_{uuid.uuid4().hex}"


def rewrite(value, mapping):
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, list):
        return [rewrite(v, mapping) for v in value]
    if isinstance(value, dict):
        return {mapping.get(k, k): rewrite(v, mapping) for k, v in value.items()}
    return value


def existing(item, owner):
    # Private version/work results remain owner-scoped. Shared results may be reused across uploaders.
    private = item.kind in {*STAGES, "work", "output", "work_trace"} or item.settings.get("work_id")
    statement = select(ImportItem).join(RemoteImport, RemoteImport.import_id == ImportItem.import_id).where(
        ImportItem.kind == item.kind, ImportItem.content_hash == item.content_hash, RemoteImport.status == "done")
    if private:
        statement = statement.where(RemoteImport.owner == owner)
    for row in db.rows(statement):
        target = get_record(item.kind, row["target_id"])
        if target:
            if target.get("work_id") and get_record("work", target["work_id"])["owner"] != owner:
                continue
            if target.get("trace_id"):
                wt = get_record("work_trace", target["trace_id"])
                if wt and get_record("work", wt["work_id"])["owner"] != owner:
                    continue
            return row
    return None


def embedding_problems(item):
    from app.core.embedding.embedders import OPENAI_EMBEDDING_DIMENSIONS
    errors = []
    if item.kind == "index":
        specs = {s["name"]: s.get("embedder") for s in item.settings.get("indexes", []) if s.get("embedder")}
    elif item.kind == "embedding":
        specs = {"chunk": item.settings.get("embed")}
    else:
        return errors
    if set(specs) != {e.index for e in item.embeddings}:
        # An all-BM25 index has no embedding metadata.
        errors.append("임베딩 모델 설정이 manifest와 다릅니다.")
    for emb in item.embeddings:
        step = specs.get(emb.index) or {}
        try:
            from app import operators
            params = operators.get("embed", step.get("op", "")).parse(step.get("params") or {}).model_dump()
        except (NoResultFound, ValueError):
            errors.append("임베딩 모델 설정을 원격에서 확인할 수 없어요.")
            continue
        model = params.get("model")
        dim = params.get("dim") or params.get("dimensions")
        if emb.op == "hash":
            dim = params.get("dim") or 256
            model = f"hash-{dim}"
        elif emb.op == "openai":
            dim = dim or OPENAI_EMBEDDING_DIMENSIONS.get(model)
        elif emb.op == "sentence_transformers":
            from app.operators.embed_ops import STParams
            dim = (STParams.model_json_schema()["x-embedding-dimensions"].get(model) or {}).get("fixed")
        if emb.op != step.get("op") or (model and emb.model != model):
            errors.append("임베딩 모델이 설정과 다릅니다.")
        if dim and dim != emb.dimension:
            errors.append("임베딩 차원이 설정과 다릅니다.")
    return errors


def preflight(manifest: Manifest, owner: str) -> dict:
    problems, warnings, creates, skips = [], [], [], []
    if manifest.format_version != FORMAT_VERSION:
        problems.append("지원하지 않는 묶음 형식 버전입니다.")
    if manifest.source.git_sha != (os.getenv("GIT_COMMIT_SHA") or git_commit_sha()):
        warnings.append("출발지와 원격의 코드 커밋이 달라요. 검색·채점 결과가 달라질 수 있어요.")
    size = sum(f.size for i in manifest.items for f in i.files)
    if size > get_settings().import_max_mb * 1024 * 1024:
        problems.append("압축을 푼 크기가 업로드 상한을 넘어요. 결과를 나누어 올려 주세요.")
    pdfs = {p.sha256: p for i in manifest.items for p in i.pdfs}
    available = {}
    for path in get_settings().pdf_dir.glob("*.pdf"):
        if path.is_file():
            available[file_sha256(path)] = path.name
    pdf_mapping = {}
    for sha, pdf in pdfs.items():
        if sha not in available:
            problems.append(f"원격에 {pdf.filename}(같은 내용)가 없어요.")
        else:
            for item in manifest.items:
                for p in item.pdfs:
                    if p.sha256 == sha:
                        pdf_mapping[p.filename] = available[sha]
    hashes = content_hashes(manifest.items)
    for item in manifest.items:
        if item.content_hash != hashes[item.key]:
            problems.append("항목 내용 해시가 맞지 않습니다.")
        problems.extend(embedding_problems(item))
        found = existing(item, owner)
        (skips if found else creates).append({"key": item.key, "kind": item.kind,
            "original_id": item.original_id, "target_id": found["target_id"] if found else None})
    return {"ok": not problems, "create": creates, "skip": skips, "problems": list(dict.fromkeys(problems)),
        "warnings": list(dict.fromkeys(warnings)), "pdf_mapping": pdf_mapping,
        "message": f"{len(creates)}개를 새로 올리고 {len(skips)}개는 이미 있어요."}


def validate_graph(manifest, data):
    by_kind_id = {(i.kind, i.original_id): i for i in manifest.items}
    by_path = {i.original_id: data[i.key] for i in manifest.items if i.kind == "artifact"}
    all_ids = {i.original_id: i.key for i in manifest.items}
    for item in manifest.items:
        if item.kind == "artifact":
            row = item.settings
        else:
            row = data[item.key]["record"]
        required = []
        if item.kind == "artifact":
            parts = item.original_id.split("/")
            if parts[0] == "indexes":
                parent = by_kind_id.get(("index", parts[1]))
                if not parent:
                    raise ValueError("색인 산출물의 상위 색인이 빠졌습니다.")
                required.append(parent.key)
        for field, kind in (("work_id", "work"), ("index_version", "index"), ("experiment_id", "experiment"),
                            ("parent_experiment_id", "experiment"), ("run_id", "run"), ("parent_stage_id", "trace")):
            if row.get(field) and not (item.kind == kind and row.get(field) == item.original_id):
                dep = by_kind_id.get((kind, row[field]))
                if dep is None:
                    raise ValueError(f"{item.kind} 결과의 {field} 의존 항목이 빠졌습니다.")
                required.append(dep.key)
        scan = data[item.key] if item.kind != "artifact" else Collector._artifact_json({
            "format": item.settings["format"], "payload": data[item.key]})
        for obj in objects(scan):
            if obj.get("kind") in {"version", "preview", "work", "index", "archive"} and obj.get("record_id"):
                if obj["record_id"] not in all_ids:
                    raise ValueError("원래 입력 버전의 계보가 빠졌습니다.")
                required.append(all_ids[obj["record_id"]])
            if obj.get("content_ref"):
                ref = by_kind_id.get(("input", obj["content_ref"].get("sha256")))
                if ref is None:
                    raise ValueError("설정의 직접 입력 원문이 빠졌습니다.")
                required.append(ref.key)
        # Every embedded reference to a bundled entity must be declared for guarded deletion.
        required.extend(all_ids[v] for v in strings(scan) if v in all_ids and all_ids[v] != item.key)
        if set(required) - set(item.dependencies) - {item.key}:
            raise ValueError("manifest에 결과 의존 관계가 빠졌습니다.")
        if item.kind == "index":
            prefix = f"indexes/{item.original_id}/"
            names = ("chunks.jsonl", "repr.jsonl", "docs.jsonl", "vector_manifest.jsonl", "vectors.npy", "manifest.json")
            if any(prefix + n not in by_path for n in names):
                raise ValueError("색인 복원에 필요한 청크·벡터 파일이 빠졌습니다.")
            array = validate_array(by_path[prefix + "vectors.npy"])
            chunks = [Chunk.model_validate(json_loads(l)) for l in by_path[prefix + "chunks.jsonl"].splitlines() if l.strip()]
            vector_rows = [json_loads(l) for l in by_path[prefix + "vector_manifest.jsonl"].splitlines() if l.strip()]
            reps = [json_loads(l) for l in by_path[prefix + "repr.jsonl"].splitlines() if l.strip()]
            if (len(chunks) != row["chunk_count"] or (len(array) and array.shape[1] != row["embedding_dim"])
                    or len(vector_rows) != len(array) or {m["vector_row"] for m in vector_rows} != set(range(len(array)))):
                raise ValueError("색인 청크·벡터 개수 또는 차원이 맞지 않습니다.")
            ids = {c.chunk_id for c in chunks}
            specs = {s["name"] for s in row["pipeline"]["indexes"]}
            if any(m["chunk_id"] not in ids or m["index"] not in specs for m in vector_rows + reps):
                raise ValueError("벡터·색인 텍스트가 없는 청크 또는 모델을 가리킵니다.")
            if item.embeddings != [Embedding.model_validate(e) for e in embedding_info(item.kind, row, data[item.key])]:
                raise ValueError("색인 모델·차원이 manifest와 다릅니다.")
            saved = json_loads(by_path[prefix + "manifest.json"])
            for emb in item.embeddings:
                actual = (saved.get("indexes", {}).get(emb.index) or {}).get("model")
                if actual and actual != emb.model:
                    raise ValueError("색인에 저장된 임베딩 모델과 manifest가 다릅니다.")
        elif item.kind in STAGES:
            expected = row["inputs"].get("settings") or {}
            if expected != item.settings:
                raise ValueError("버전 설정이 manifest와 다릅니다.")
        # PDFs cannot be silently omitted from the manifest.
        declared_pdfs = {p.filename: p.sha256 for p in item.pdfs}
        for obj in objects(scan):
            name = obj.get("source_file")
            if isinstance(name, str) and name.lower().endswith(".pdf"):
                if name not in declared_pdfs or (obj.get("sha256") and obj["sha256"] != declared_pdfs[name]):
                    raise ValueError("사용한 PDF 해시가 manifest에서 빠졌거나 다릅니다.")


def queue_import(path: Path, owner: str) -> dict:
    manifest, data = read_bundle(path)
    try:
        validate_graph(manifest, data)
    except (KeyError, TypeError, IndexError, RecursionError) as exc:
        raise ValueError("결과 JSON의 필수 값·의존 관계가 올바르지 않습니다.") from exc
    check = preflight(manifest, owner)
    if not check["ok"]:
        raise Conflict(" ".join(check["problems"]), check=check)
    import_id = new_id("import")
    staged = staging_dir() / f"{import_id}.zip"
    path.replace(staged)
    try:
        with db.transaction() as session:
            record = RemoteImport(import_id=import_id, owner=owner, created_at=utcnow().isoformat(),
                                  status="queued", manifest=manifest.model_dump())
            session.add(record)
            job = queue.enqueue(queue.REMOTE_IMPORT, {"import_id": import_id}, owner,
                                progress=queue.progress_value("원격 가져오기 대기 중"))
            record.job_id = job["job_id"]
        return {"import_id": import_id, "job_id": job["job_id"]}
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def staging_dir():
    path = get_settings().artifact_dir / "imports"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def install(import_id: str, owner: str, path: Path, progress=lambda *args: None):
    from app.pipeline import index_store
    from app.storage import vector_store
    manifest, data = read_bundle(path)
    try:
        validate_graph(manifest, data)
    except (KeyError, TypeError, IndexError, RecursionError) as exc:
        raise ValueError("결과 JSON의 필수 값·의존 관계가 올바르지 않습니다.") from exc
    check = preflight(manifest, owner)
    if not check["ok"]:
        raise ValueError(" ".join(check["problems"]))
    allocated_indexes = []
    try:
        with db.transaction() as session:
            # Recheck under the write lock: simultaneous imports must not create duplicates.
            found = {i.key: existing(i, owner) for i in manifest.items}
            targets, mapping = {}, dict(check["pdf_mapping"])
            for item in manifest.items:
                if item.kind == "artifact":
                    continue
                rid = item.original_id
                target = found[item.key]["target_id"] if found[item.key] else (new_id("idx_import") if item.kind == "index" else new_id("trace") if item.kind == "work_trace" else rid)
                if not found[item.key] and (get_record(item.kind, target) or session.get(Job, target)
                        or item.kind == "index" and db.scalar(select(Artifact.path).where(
                            Artifact.path.startswith(f"indexes/{target}/", autoescape=True)).limit(1))):
                    if item.kind == "input":
                        if get_record("input", rid) != data[item.key]["record"]:
                            # Content-addressed input identity remains its SHA, timestamps are irrelevant.
                            if get_record("input", rid)["text"] != data[item.key]["record"]["text"]:
                                raise ValueError("직접 입력 원문 해시가 충돌합니다.")
                        found[item.key] = {"target_id": rid}
                    else:
                        target = new_id(item.kind)
                targets[item.key] = target
                mapping[rid] = target
            for item in manifest.items:
                if item.kind == "artifact":
                    parts = item.original_id.split("/")
                    if parts[0] == "indexes" and len(parts) == 3:
                        target = f"indexes/{mapping.get(parts[1], parts[1])}/{parts[2]}"
                    else:
                        target = item.original_id
                        for old, new in list(mapping.items()):
                            if old != new and target.endswith(f"__{old}.jsonl"):
                                target = target[:-len(old + '.jsonl')] + new + ".jsonl"
                    if found[item.key]:
                        target = found[item.key]["target_id"]
                    elif get_record("artifact", target):
                        target = f"{parts[0]}/{new_id('sync')}/{parts[-1]}"
                    targets[item.key] = target
                    mapping[item.original_id] = target
            # Reused stages/runs keep their existing trace-group identity.
            for item in manifest.items:
                if found[item.key] and item.kind != "artifact":
                    source_row = data[item.key]["record"]
                    target_row = get_record(item.kind, targets[item.key])
                    for field in ("trace_id", "active_attempt", "experiment_attempt"):
                        if source_row.get(field) and target_row.get(field):
                            mapping[source_row[field]] = target_row[field]
            # Trace groups and attempt/note IDs also have identity even without their own row.
            for value in data.values():
                if not isinstance(value, dict):
                    continue
                for obj in objects(value):
                    for field in ("trace_id", "active_attempt", "experiment_attempt", "note_id"):
                        old = obj.get(field)
                        if old and old not in mapping:
                            mapping[old] = new_id(field)
            total = len(manifest.items)
            for n, item in enumerate(manifest.items, 1):
                progress("결과·계보를 가져오는 중", n, total)
                target = targets[item.key]
                reused = found[item.key] is not None
                if not reused:
                    if item.kind == "artifact":
                        raw = data[item.key]
                        ext = item.settings["format"]
                        if ext == "json":
                            raw = canonical(rewrite(json_loads(raw), mapping))
                        elif ext == "jsonl":
                            raw = b"".join(canonical(rewrite(json_loads(l), mapping)) + b"\n" for l in raw.splitlines() if l.strip())
                        session.add(Artifact(path=target, category=target.split("/")[0], format=ext,
                            byte_count=len(raw), payload=raw, updated_at=utcnow().isoformat(),
                            work_id=mapping.get(item.settings["work_id"], item.settings["work_id"])))
                    else:
                        envelope = rewrite(data[item.key], mapping)
                        row = envelope["record"]
                        for field in ("owner", "created_by", "updated_by"):
                            if field in row:
                                row[field] = owner
                        if item.kind == "experiment":
                            import yaml
                            from app.config import stable_hash
                            config = rewrite(pipeline_yaml(data[item.key]["record"]["config_yaml"]), mapping)
                            row["config_yaml"] = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
                            row["pipeline_config_hash"] = stable_hash({k: v for k, v in config.items() if k not in {"name", "cache"}})
                            # Retain source metrics; remote evaluation always creates a separate experiment.
                            opts = row.get("notes") or {}
                            opts["remote_sync"] = {"score_origin": "local", "import_id": import_id,
                                "evaluation_cases": envelope.get("evaluation_cases")}
                            row["notes"] = opts
                        session.add(KINDS[item.kind](**row))
                        for field, model in (("notes", ExperimentNote), ("revisions", NoteRevision), ("evaluations", EvalResult)):
                            for child in envelope.get(field, []):
                                for actor in ("created_by", "updated_by", "saved_by"):
                                    if actor in child:
                                        child[actor] = owner
                                session.add(model(**child))
                        if item.kind == "index" and row["embedding_dim"]:
                            allocated_indexes.append(target)
                session.add(ImportItem(import_id=import_id, item_key=item.key, kind=item.kind,
                    original_id=item.original_id, target_id=target, content_hash=item.content_hash,
                    created=int(not reused), dependencies=[{"kind": dep.split(":", 1)[0], "target_id": targets[dep]}
                                                         for dep in item.dependencies]))
            session.flush()
            index_store.clear_caches()
            for target in allocated_indexes:
                progress("저장된 벡터로 검색 색인을 복원하는 중")
                index_store.ensure_vector_index(target)  # delegates to vector_store.restore_if_missing
            session.execute(update(RemoteImport).where(RemoteImport.import_id == import_id).values(status="done", error=None))
        return {"import_id": import_id, "items": [{"key": i.key, "target_id": targets[i.key]} for i in manifest.items]}
    except BaseException:
        index_store.clear_caches()
        for target in allocated_indexes:
            try:
                vector_store.drop(target)
            except Exception:
                pass  # No record is published; an orphan can be removed by normal storage maintenance.
        raise


def execute(job, key, progress):
    import_id = job["payload"]["import_id"]
    path = staging_dir() / f"{import_id}.zip"
    record = get_import(import_id, job["owner"])
    if record["status"] == "done":
        return {"import_id": import_id, "items": record["items"]}
    try:
        db.execute(update(RemoteImport).where(RemoteImport.import_id == import_id).values(status="running"))
        result = install(import_id, job["owner"], path, progress)
        path.unlink(missing_ok=True)
        return result
    except Exception as exc:
        db.execute(update(RemoteImport).where(RemoteImport.import_id == import_id).values(status="failed", error=str(exc)))
        path.unlink(missing_ok=True)
        raise


def list_imports(owner):
    return db.rows(select(RemoteImport.import_id, RemoteImport.owner, RemoteImport.created_at, RemoteImport.status,
        RemoteImport.job_id, RemoteImport.error).where(RemoteImport.owner == owner).order_by(RemoteImport.created_at.desc()).limit(200))


def get_import(import_id, owner):
    row = db.row(select(RemoteImport).where(RemoteImport.import_id == import_id, RemoteImport.owner == owner))
    if row is None:
        raise NoResultFound("가져오기 이력을 찾을 수 없습니다.")
    return {**row, "items": db.rows(select(ImportItem).where(ImportItem.import_id == import_id))}


def provenance(kind, target, owner):
    if kind == "pdf":
        kind = "parsing"
    kinds = [kind]
    if kind in STAGES:
        kinds += ["index", "output", "artifact"]
    for item in db.rows(select(ImportItem).where(ImportItem.kind.in_(kinds), ImportItem.target_id == target)):
        record = db.row(select(RemoteImport).where(RemoteImport.import_id == item["import_id"], RemoteImport.status == "done"))
        if not record:
            continue
        entity = get_record(item["kind"], target)
        if not entity:
            continue
        if entity.get("owner") and item["kind"] != "experiment" and entity["owner"] != owner:
            continue
        if entity.get("work_id") and get_record("work", entity["work_id"])["owner"] != owner:
            continue
        if entity.get("trace_id"):
            wt = get_record("work_trace", entity["trace_id"])
            if wt and get_record("work", wt["work_id"])["owner"] != owner:
                continue
        return {"import_id": record["import_id"], "uploader": record["owner"],
                "device": record["manifest"]["source"]["device"], "git_sha": record["manifest"]["source"]["git_sha"],
                "score_origin": "local" if item["kind"] in {"experiment", "run"} else None}
    return None


def delete_import(import_id, owner):
    from app.pipeline import index_store
    from app.storage import vector_store
    with db.transaction() as session:
        record = get_import(import_id, owner)
        if record["status"] in {"running", "queued"}:
            raise Conflict("가져오기가 끝난 뒤 삭제할 수 있어요.")
        items = [i for i in record["items"] if i["created"]]
        ids = {i["target_id"] for i in items}
        for other in db.rows(select(ImportItem).join(RemoteImport, RemoteImport.import_id == ImportItem.import_id)
                             .where(ImportItem.import_id != import_id, RemoteImport.status == "done")):
            if other["target_id"] in ids or any(d["target_id"] in ids for d in other["dependencies"]):
                raise Conflict("다른 가져오기 결과가 이 결과를 사용하고 있어요. 의존 결과를 먼저 삭제해 주세요.")
        # Check native consumers too, including JSON-based stage inputs and experiment data selections.
        for job in db.rows(select(Job.payload).where(Job.status.in_(("queued", "running")))):
            if any(v in ids for v in strings(job["payload"])):
                raise Conflict("기다리거나 실행 중인 작업이 이 결과를 사용하고 있어요.")
        for model in (Experiment, Run, StageTrace, IndexVersionRecord, LabRun, RagWork, WorkOutput, WorkTrace, Artifact,
                      ExperimentNote, NoteRevision, EvalResult):
            columns = [c for c in model.__table__.columns if c.key != "payload" or model != Artifact]
            for row in db.rows(select(*columns)):
                if str(row[primary(model)]) in ids:
                    continue
                if any(v in ids for v in strings(row)):
                    if model == EvalResult and row["run_id"] in ids:
                        continue
                    if model in {ExperimentNote, NoteRevision} and row.get("experiment_id") in ids:
                        continue
                    if model == NoteRevision and db.scalar(select(ExperimentNote.experiment_id).where(
                            ExperimentNote.note_id == row["note_id"])) in ids:
                        continue
                    raise Conflict(f"다른 결과({model.__tablename__})가 이 결과를 사용하고 있어요.")
        for item in items:
            target, kind = item["target_id"], item["kind"]
            if kind == "experiment":
                note_ids = select(ExperimentNote.note_id).where(ExperimentNote.experiment_id == target)
                session.execute(delete(NoteRevision).where(NoteRevision.note_id.in_(note_ids)))
                session.execute(delete(ExperimentNote).where(ExperimentNote.experiment_id == target))
            if kind == "run":
                session.execute(delete(EvalResult).where(EvalResult.run_id == target))
            model = KINDS[kind]
            session.execute(delete(model).where(getattr(model, primary(model)) == target))
        session.execute(update(RemoteImport).where(RemoteImport.import_id == import_id).values(status="deleted"))
    index_store.clear_caches()
    for item in items:
        if item["kind"] == "index":
            vector_store.drop(item["target_id"])
    return {"import_id": import_id, "status": "deleted"}
