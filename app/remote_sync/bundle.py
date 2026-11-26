"""Bundle collection and bounded ZIP verification. ZIP entries are never extracted."""
from __future__ import annotations

import base64
import hashlib
import io
import math
import os
import stat
import re
import zipfile
from pathlib import Path

import numpy as np
from sqlalchemy import select
from sqlalchemy.exc import NoResultFound

from app.config import get_settings, git_commit_sha
from app.core.parsing.pymupdf_parser import file_sha256
from app.remote_sync.schema import (FORMAT_VERSION, MAX_FILES, MAX_MANIFEST, KINDS, STAGES, Embedding, File, Item,
    Manifest, canonical, content_hashes, digest, json_loads, validate_record, pipeline_yaml)
from app.schemas.models import Chunk, Document, utcnow
from app.storage import artifacts, db
from app.storage.models import (Artifact, EvalResult, Experiment, ExperimentNote, IndexVersionRecord,
    InputBlob, LabRun, NoteRevision, RagWork, Run, StageTrace, TeamMember, WorkOutput, WorkTrace)


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def objects(value):
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from objects(v)
    elif isinstance(value, list):
        for v in value:
            yield from objects(v)


def primary(model):
    return list(model.__table__.primary_key.columns)[0].key


def get_record(kind, record_id):
    model = KINDS[kind]
    return db.row(select(model).where(getattr(model, primary(model)) == record_id))


def version_kind(row):
    return next(k for k, stage in STAGES.items() if stage == row["stage"])


class Collector:
    def __init__(self, owner: str):
        self.owner = owner
        self.entries: dict[str, tuple[dict, set[str]]] = {}
        self.index_ids = {r["index_version"] for r in db.rows(select(IndexVersionRecord.index_version))}
        self.output_ids = {r["attempt_id"] for r in db.rows(select(WorkOutput.attempt_id))}
        self.work_ids = {r["work_id"] for r in db.rows(select(RagWork.work_id))}
        self.run_ids = {r["run_id"] for r in db.rows(select(Run.run_id))}
        self.artifact_paths = {r["path"] for r in db.rows(select(Artifact.path))}

    def add(self, kind: str, record_id: str) -> str:
        if kind == "pdf":
            kind = "parsing"
        if kind in STAGES and not get_record(kind, record_id):
            if get_record("index", record_id):
                kind = "index"
            elif get_record("output", record_id):
                kind = "output"
            elif kind == "parsing" and get_record("artifact", record_id):
                kind = "artifact"
        if kind not in KINDS:
            raise ValueError(f"지원하지 않는 항목 종류: {kind}")
        row = get_record(kind, record_id)
        if row is None:
            raise NoResultFound(f"내보낼 {kind} 결과를 찾을 수 없습니다.")
        if kind in STAGES:
            kind = version_kind(row)
        key = f"{kind}:{record_id}"
        if key in self.entries:
            return key
        if "owner" in row and row["owner"] != self.owner and kind != "experiment":
            raise NoResultFound("내보낼 결과를 찾을 수 없습니다.")
        if row.get("work_id"):
            work = get_record("work", row["work_id"])
            if not work or work["owner"] != self.owner:
                raise NoResultFound("내보낼 결과를 찾을 수 없습니다.")
        if kind in {"run", "trace"}:
            wt = get_record("work_trace", row["trace_id"])
            if wt and get_record("work", wt["work_id"])["owner"] != self.owner:
                raise NoResultFound("내보낼 결과를 찾을 수 없습니다.")
        if row.get("status") in {"queued", "running", "building", "created"}:
            raise ValueError("진행 중인 결과는 끝난 뒤 올릴 수 있습니다.")
        envelope = {"record": row}
        deps: set[str] = set()
        self.entries[key] = (envelope, deps)

        def add(k, rid):
            if rid:
                dep = self.add(k, rid)
                if dep != key:
                    deps.add(dep)

        if row.get("work_id"):
            add("work", row["work_id"])
        if kind == "artifact":
            parts = record_id.split("/")
            if parts[0] == "indexes" and len(parts) == 3 and parts[1] in self.index_ids:
                add("index", parts[1])
            elif parts[0] == "parsed" and record_id.endswith(".jsonl"):
                source_index = record_id.removesuffix(".jsonl").rsplit("__", 1)[-1]
                if source_index in self.index_ids:
                    add("index", source_index)
        if kind == "experiment":
            add("index", row["index_version"])
            add("experiment", row["parent_experiment_id"])
            notes = db.rows(select(ExperimentNote).where(ExperimentNote.experiment_id == record_id))
            envelope["notes"] = notes
            envelope["revisions"] = db.rows(select(NoteRevision).where(NoteRevision.note_id.in_([n["note_id"] for n in notes])))
            for run in db.rows(select(Run.run_id).where(Run.experiment_id == record_id)):
                add("run", run["run_id"])
            # Preserve the exact evaluation questions, including gold answers, if available.
            opts = row.get("notes") or {}
            if not opts.get("questions"):
                from app.evaluation.dataset import load_dataset
                try:
                    cases, dv = load_dataset(row["dataset_name"])
                    if dv == row["dataset_version"]:
                        envelope["evaluation_cases"] = [c.model_dump(mode="json") for c in cases]
                except (FileNotFoundError, ValueError, TypeError):
                    pass
        elif kind == "run":
            add("experiment", row["experiment_id"])
            add("index", row["index_version"])
            envelope["evaluations"] = db.rows(select(EvalResult).where(EvalResult.run_id == record_id))
        elif kind == "index":
            prefix = f"indexes/{record_id}/"
            for artifact in db.rows(select(Artifact.path).where(Artifact.path.startswith(prefix, autoescape=True))):
                add("artifact", artifact["path"])
            for artifact in db.rows(select(Artifact.path).where(Artifact.category == "parsed")):
                if artifact["path"].endswith(f"__{record_id}.jsonl"):
                    add("artifact", artifact["path"])
        elif kind == "work":
            for output in db.rows(select(WorkOutput.attempt_id).where(WorkOutput.work_id == record_id)):
                add("output", output["attempt_id"])
            for wt in db.rows(select(WorkTrace.trace_id).where(WorkTrace.work_id == record_id)):
                add("work_trace", wt["trace_id"])
        if row.get("trace_id"):
            for trace in db.rows(select(StageTrace.stage_id).where(StageTrace.trace_id == row["trace_id"])):
                add("trace", trace["stage_id"])
            wt = get_record("work_trace", row["trace_id"])
            if wt:
                add("work_trace", row["trace_id"])
        scan = row if kind != "artifact" else self._artifact_json(row)
        for obj in objects(scan):
            rid = obj.get("record_id")
            refkind = obj.get("kind")
            if isinstance(rid, str) and refkind in {"version", "preview", "work", "index", "archive"}:
                if refkind in {"version", "preview"}:
                    found = get_record("embedding", rid)
                    if found:
                        add(version_kind(found), rid)
                    else:
                        raise ValueError("원래 입력 버전이 없습니다. 계보를 복원한 뒤 올려 주세요.")
                else:
                    add({"work": "output", "index": "index", "archive": "artifact"}[refkind], rid)
            ref = obj.get("content_ref")
            if isinstance(ref, dict) and ref.get("sha256"):
                add("input", ref["sha256"])
        for value in set(strings(scan)):
            if value == record_id:
                continue
            if value.startswith(tuple(f"{category}/" for category in artifacts.CATEGORIES)) and value.endswith((".json", ".jsonl", ".npy")):
                if value in self.artifact_paths:
                    add("artifact", value)
                else:
                    raise ValueError("결과가 참조하는 산출물이 없습니다. 원본 결과를 확인하세요.")
            elif value in self.index_ids:
                add("index", value)
            elif kind in {"output", "work"} and value in self.output_ids:
                add("output", value)
            elif value in self.work_ids:
                add("work", value)
            elif value in self.run_ids:
                add("run", value)
        return key

    @staticmethod
    def _artifact_json(row):
        if row["format"] == "json":
            return json_loads(row["payload"])
        if row["format"] == "jsonl":
            return [json_loads(line) for line in row["payload"].splitlines() if line.strip()]
        return {}


def embedding_info(kind: str, row: dict, envelope: dict) -> list[dict]:
    from app.core.embedding.embedders import HASH_EMBEDDING_DIM_DEFAULT
    out = []
    if kind == "index":
        specs = [(s["name"], s.get("embedder"), row["embedding_dim"]) for s in row["pipeline"]["indexes"]]
    elif kind == "embedding":
        specs = [("chunk", row["inputs"]["settings"]["embed"], row["payload"]["dim"])]
    else:
        return out
    for name, step, dim in specs:
        if step and dim:
            params = step.get("params", {})
            model = params.get("model")
            if step["op"] == "hash":
                model = f"hash-{params.get('dim') or HASH_EMBEDDING_DIM_DEFAULT}"
            if not model:
                from app import operators
                model = operators.get("embed", step["op"]).parse(params).model_dump().get("model")
            out.append({"index": name, "op": step["op"], "model": model or step["op"], "dimension": dim})
    return out


def export_bundle(items: list[str], owner: str, destination: Path, device: str = "내 컴퓨터") -> Manifest:
    collector = Collector(owner)
    with db.session():
        for selected in items:
            kind, sep, rid = selected.partition(":")
            if not sep:
                raise ValueError("항목은 embedding:ID처럼 입력하세요.")
            collector.add(kind, rid)
        entries = collector.entries
        keys_by_id = {key.split(":", 1)[1]: key for key in entries}
        for key, (envelope, deps) in entries.items():
            row = envelope["record"]
            scan = Collector._artifact_json(row) if isinstance(row.get("payload"), bytes) else envelope
            deps.update(keys_by_id[v] for v in strings(scan) if v in keys_by_id and keys_by_id[v] != key)
        pdfs = {}
        for envelope, _ in entries.values():
            row = envelope["record"]
            scan = Collector._artifact_json(row) if "payload" in row and isinstance(row["payload"], bytes) else envelope
            for obj in objects(scan):
                if isinstance(obj.get("sha256"), str) and obj.get("source_file", "").lower().endswith(".pdf"):
                    pdfs[obj["source_file"]] = {"filename": obj["source_file"], "sha256": obj["sha256"]}
        # Older archives do not carry a fingerprint. Resolve it from local source PDFs.
        names = set()
        own_pdf_names = {}
        for entry_key, (envelope, _) in entries.items():
            row = envelope["record"]
            scan = Collector._artifact_json(row) if isinstance(row.get("payload"), bytes) else row
            local_names = set()
            for obj in objects(scan):
                for field in ("source_file", "gold_source_file", "filename"):
                    if isinstance(obj.get(field), str) and obj[field].lower().endswith(".pdf"):
                        local_names.add(obj[field])
                for field in ("source_files", "documents"):
                    if isinstance(obj.get(field), list):
                        local_names.update(n for n in obj[field] if isinstance(n, str) and n.lower().endswith(".pdf"))
            own_pdf_names[entry_key] = local_names
            names.update(local_names)
        for filename in sorted(names - pdfs.keys()):
            path = get_settings().pdf_dir / filename
            if path.parent != get_settings().pdf_dir or not path.is_file():
                raise ValueError(f"원본 {filename}의 PDF 해시를 확인할 수 없습니다.")
            pdfs[filename] = {"filename": filename, "sha256": file_sha256(path)}
        item_pdfs = {}
        for key in entries:
            seen, pending, used = set(), [key], set()
            while pending:
                dependency = pending.pop()
                if dependency in seen:
                    continue
                seen.add(dependency)
                used.update(own_pdf_names[dependency])
                pending.extend(entries[dependency][1] - seen)
            item_pdfs[key] = [pdfs[n] for n in sorted(used)]
        manifest_items = []
        file_number = 0
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for key, (envelope, deps) in sorted(entries.items()):
                kind, rid = key.split(":", 1)
                row = envelope["record"]
                settings = row.get("pipeline") or (row.get("inputs") or {}).get("settings") or row.get("config") or (row.get("state") or {}).get("configs") or {}
                if kind == "experiment":
                    settings = pipeline_yaml(row["config_yaml"])
                files = []

                def write(raw, ext):
                    nonlocal file_number
                    path = f"files/{file_number:05d}.{ext}"
                    file_number += 1
                    archive.writestr(path, raw)
                    files.append(File(path=path, sha256=hashlib.sha256(raw).hexdigest(), size=len(raw)))

                if kind == "artifact":
                    settings = {k: row[k] for k in ("category", "format", "work_id", "updated_at")}
                    write(row["payload"], row["format"])
                else:
                    envelope = json_loads(db.dumps(envelope).encode())
                    if kind in STAGES and isinstance(envelope["record"]["payload"].get("rows"), list):
                        rows = envelope["record"]["payload"].pop("rows")
                        write(b"".join(canonical(r) + b"\n" for r in rows), "jsonl")
                    write(canonical(envelope), "json")
                item = Item(key=key, kind=kind, original_id=rid, content_hash="0" * 64,
                            dependencies=sorted(deps), files=files, settings=settings, config_hash=digest(settings),
                            embeddings=embedding_info(kind, row, envelope), pdfs=item_pdfs[key])
                manifest_items.append(item)
            hashes = content_hashes(manifest_items)
            for item in manifest_items:
                item.content_hash = hashes[item.key]
            manifest = Manifest(format_version=FORMAT_VERSION, created_at=utcnow().isoformat(),
                source={"git_sha": os.getenv("GIT_COMMIT_SHA") or git_commit_sha(), "device": device}, uploader={"owner": owner,
                "nickname": db.scalar(select(TeamMember.display_name).where(TeamMember.account == owner)) or ""},
                items=manifest_items)
            raw_manifest = canonical(manifest.model_dump())
            if len(raw_manifest) > MAX_MANIFEST:
                raise ValueError("선택한 결과가 너무 많습니다. 나누어 올려 주세요.")
            archive.writestr("manifest.json", raw_manifest)
    return manifest


def validate_array(raw: bytes) -> np.ndarray:
    # Read the small header BEFORE np.load: a forged shape must not allocate arbitrary memory.
    stream = io.BytesIO(raw)
    try:
        version = np.lib.format.read_magic(stream)
        if version == (1, 0):
            shape, _, dtype = np.lib.format.read_array_header_1_0(stream)
        elif version == (2, 0):
            shape, _, dtype = np.lib.format.read_array_header_2_0(stream)
        else:
            raise ValueError("지원하지 않는 벡터 형식입니다.")
        if (dtype.kind != "f" or dtype.itemsize != 4 or len(shape) != 2 or shape[1] > 65536
                or math.prod(shape) * dtype.itemsize != len(raw) - stream.tell()):
            raise ValueError("벡터의 자료형·차원·크기가 올바르지 않습니다.")
        array = np.load(io.BytesIO(raw), allow_pickle=False)
        if not np.isfinite(array).all():
            raise ValueError("벡터에 올바르지 않은 숫자가 있습니다.")
        return array
    except (EOFError, OSError, OverflowError) as exc:
        raise ValueError("벡터 파일을 읽을 수 없습니다.") from exc


def validate_envelope(item: Item, envelope: dict):
    allowed = {"record"}
    if item.kind == "experiment":
        allowed |= {"notes", "revisions", "evaluation_cases"}
    elif item.kind == "run":
        allowed |= {"evaluations"}
    if not isinstance(envelope, dict) or set(envelope) - allowed or "record" not in envelope:
        raise ValueError("결과 JSON 구조가 올바르지 않습니다.")
    row = validate_record(KINDS[item.kind], envelope["record"])
    if str(row[primary(KINDS[item.kind])]) != item.original_id:
        raise ValueError("결과 ID가 manifest와 다릅니다.")
    if item.kind in STAGES and row["stage"] != STAGES[item.kind]:
        raise ValueError("버전 단계가 manifest와 다릅니다.")
    if row.get("status") in {"building", "queued", "running", "created"}:
        raise ValueError("완료되지 않은 결과는 가져올 수 없습니다.")
    for name, model in (("notes", ExperimentNote), ("revisions", NoteRevision), ("evaluations", EvalResult)):
        for child in envelope.get(name, []):
            validate_record(model, child)
            if name == "notes" and child["experiment_id"] != item.original_id:
                raise ValueError("실험 노트의 소속이 다릅니다.")
            if name == "revisions" and child["note_id"] not in {n["note_id"] for n in envelope.get("notes", [])}:
                raise ValueError("노트 수정 이력의 소속이 다릅니다.")
            if name == "evaluations" and (child["run_id"] != item.original_id or child["experiment_id"] != row["experiment_id"]):
                raise ValueError("지표의 실행·실험 소속이 다릅니다.")
    if "evaluation_cases" in envelope:
        from app.schemas.models import EvaluationCase
        for case in envelope["evaluation_cases"]:
            EvaluationCase.model_validate(case)
    if item.kind == "index" and row["pipeline"] != item.settings:
        raise ValueError("색인 설정이 manifest와 다릅니다.")
    if item.kind == "experiment" and pipeline_yaml(row["config_yaml"]) != item.settings:
        raise ValueError("실험 설정이 manifest와 다릅니다.")
    if item.kind == "input" and hashlib.sha256(row["text"].encode()).hexdigest() != item.original_id:
        raise ValueError("직접 입력 원문의 해시가 다릅니다.")
    if item.kind == "parsing":
        for doc in row["payload"]["documents"]:
            Document.model_validate(doc)
    if item.kind == "chunking":
        for chunk in row["payload"]["rows"]:
            Chunk.model_validate(chunk)
    if item.kind == "embedding":
        payload = row["payload"]
        if (not isinstance(payload.get("model"), str) or type(payload.get("dim")) is not int
                or not 1 <= payload["dim"] <= 65536 or not isinstance(payload.get("chunk_ids"), list)
                or any(not isinstance(cid, str) for cid in payload["chunk_ids"])
                or not isinstance(payload.get("vectors_f32"), str)):
            raise ValueError("임베딩 결과의 JSON 구조가 올바르지 않습니다.")
        matrix = base64.b64decode(payload["vectors_f32"], validate=True)
        if len(matrix) != len(payload["chunk_ids"]) * payload["dim"] * 4:
            raise ValueError("임베딩 벡터의 개수·차원이 맞지 않습니다.")
        if not np.isfinite(np.frombuffer(matrix, dtype="<f4")).all():
            raise ValueError("임베딩 벡터에 올바르지 않은 숫자가 있습니다.")
        if not item.embeddings or item.embeddings[0].model != payload["model"]:
            raise ValueError("저장된 임베딩 모델이 manifest와 다릅니다.")
        if item.embeddings != [Embedding.model_validate(e) for e in embedding_info(item.kind, row, envelope)]:
            raise ValueError("임베딩 모델·차원이 manifest와 다릅니다.")


def read_bundle(path: Path) -> tuple[Manifest, dict[str, dict | bytes]]:
    limit = get_settings().import_max_mb * 1024 * 1024
    if path.stat().st_size > limit:
        raise ValueError("업로드 크기 상한을 넘었습니다.")
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_FILES + 1 or len({i.filename for i in infos}) != len(infos):
                raise ValueError("ZIP 파일 수가 너무 많거나 중복 파일이 있습니다.")
            total = 0
            for info in infos:
                mode = info.external_attr >> 16
                if (info.filename != "manifest.json" and not re.fullmatch(r"files/[0-9]{5}\.(json|jsonl|npy)", info.filename)
                        or info.is_dir() or (stat.S_IFMT(mode) not in {0, stat.S_IFREG}) or info.flag_bits & 1
                        or info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}):
                    raise ValueError("허용하지 않는 ZIP 파일명·링크·압축 방식입니다.")
                total += info.file_size
                if total > limit or info.file_size > limit or info.file_size > max(1024 * 1024, info.compress_size * 200):
                    raise ValueError("압축을 푼 크기가 너무 큽니다 (과대 압축 파일).")
            mi = archive.getinfo("manifest.json")
            if mi.file_size > MAX_MANIFEST:
                raise ValueError("manifest가 너무 큽니다.")
            manifest = Manifest.model_validate(json_loads(archive.read(mi)))
            if manifest.format_version != FORMAT_VERSION:
                raise ValueError("지원하지 않는 묶음 형식 버전입니다.")
            declared = {f.path for item in manifest.items for f in item.files}
            if {i.filename for i in infos} != declared | {"manifest.json"}:
                raise ValueError("ZIP 파일 목록이 manifest와 다릅니다.")
            data = {}
            hashes = content_hashes(manifest.items)
            for item in manifest.items:
                if item.content_hash != hashes[item.key]:
                    raise ValueError("항목 내용 해시가 맞지 않습니다.")
                raws = {}
                for file in item.files:
                    if archive.getinfo(file.path).file_size != file.size:
                        raise ValueError("파일 크기가 manifest와 다릅니다.")
                    raw = archive.read(file.path)
                    if hashlib.sha256(raw).hexdigest() != file.sha256:
                        raise ValueError("파일 SHA-256이 맞지 않습니다.")
                    ext = file.path.rsplit(".", 1)[-1]
                    if ext in raws:
                        raise ValueError("같은 항목에 중복된 파일 형식이 있습니다.")
                    raws[ext] = raw
                if item.kind == "artifact":
                    if set(item.settings) != {"category", "format", "work_id", "updated_at"} or len(item.files) != 1:
                        raise ValueError("산출물 메타데이터가 올바르지 않습니다.")
                    ext = item.original_id.rsplit(".", 1)[-1]
                    if item.settings["format"] != ext or item.settings["category"] != item.original_id.split("/")[0] or set(raws) != {ext}:
                        raise ValueError("산출물 확장자가 맞지 않습니다.")
                    raw = raws[ext]
                    if ext == "npy":
                        validate_array(raw)
                    elif ext == "jsonl":
                        for line in raw.splitlines():
                            if line.strip() and not isinstance(json_loads(line), dict):
                                raise ValueError("JSONL 행은 객체여야 합니다.")
                    else:
                        json_loads(raw)
                    data[item.key] = raw
                else:
                    if "json" not in raws or set(raws) - {"json", "jsonl"}:
                        raise ValueError("결과 파일 형식이 올바르지 않습니다.")
                    envelope = json_loads(raws["json"])
                    if "jsonl" in raws:
                        if item.kind not in STAGES:
                            raise ValueError("이 종류에는 JSONL을 넣을 수 없습니다.")
                        envelope["record"]["payload"]["rows"] = [json_loads(l) for l in raws["jsonl"].splitlines() if l.strip()]
                    validate_envelope(item, envelope)
                    data[item.key] = envelope
            return manifest, data
    except (zipfile.BadZipFile, KeyError, TypeError, IndexError, RecursionError) as exc:
        raise ValueError("묶음이 손상되었거나 필수 파일·값이 없습니다.") from exc
