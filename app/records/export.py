"""Turn a finished experiment in the lab database into a record directory.

`lab run` executes through the existing experiment runner and then exports with this module.
The migration of old web experiments uses the same path, so every evaluation record has the same shape.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import yaml
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import select

from app.config import ROOT, PipelineConfig
from app.evaluation.dataset import eval_dir
from app.experiments.runner import experiment_results, get_experiment
from app.records.files import RecordWriter, dumps, environment
from app.records.schema import Manifest
from app.storage import db
from app.storage.artifacts import read_bytes, read_json
from app.storage.index_records import get_index_row
from app.storage.models import Artifact
from app.storage.trace_records import load_stages

CODE_PATHS = ("app", "configs", "scripts", "lab", "requirements.txt")


def _git(*args: str, cwd: Path = ROOT) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.decode("utf-8", "replace") if out.returncode in (0, 1) else None


def code_state(cwd: Path = ROOT) -> tuple[dict[str, Any], str]:
    """Commit, branch and the uncommitted code change (tracked + untracked files under CODE_PATHS).
    Data files are not part of the diff: the dataset travels as dataset.jsonl and PDFs are matched by hash."""
    commit = (_git("rev-parse", "HEAD", cwd=cwd) or "").strip() or None
    branch = (_git("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd) or "").strip() or None
    paths = [p for p in CODE_PATHS if (cwd / p).exists()]
    diff = _git("diff", "--binary", "HEAD", "--", *paths, cwd=cwd) or "" if commit else ""
    untracked = (_git("ls-files", "--others", "--exclude-standard", "--", *paths, cwd=cwd) or "").split("\n")
    for name in filter(None, untracked):
        if "__pycache__" in name:
            continue
        diff += _git("diff", "--binary", "--no-index", "/dev/null", name, cwd=cwd) or ""
    return {"commit": commit, "branch": branch if branch != "HEAD" else None, "dirty": bool(diff)}, diff


def _resolve(reference: Any) -> Any:
    if not isinstance(reference, dict):
        return reference
    if "inline" in reference:
        return reference["inline"]
    if "artifact" in reference:
        try:
            return read_json(reference["artifact"])
        except Exception:  # noqa: BLE001 - a missing large payload keeps its summary
            return {"missing_artifact": reference["artifact"], "summary": reference.get("summary")}
    return reference


def stage_rows(results: list[dict[str, Any]]) -> Iterator[tuple[str, dict[str, Any]]]:
    for result in results:
        if not result.get("trace_id"):
            continue
        for stage in load_stages(result["trace_id"]):
            yield stage["stage_name"], {
                "question_id": result["question_id"], "repeat": result.get("repeat", 0),
                "run_id": result.get("run_id"), "trace_id": stage["trace_id"], "seq": stage["seq"],
                "operator": stage.get("operator"), "status": stage["status"],
                "duration_ms": stage.get("duration_ms"), "cache_hit": stage.get("cache_hit"),
                "config": stage.get("config_snapshot"), "input": _resolve(stage.get("input_reference")),
                "output": _resolve(stage.get("output_reference")), "error": stage.get("error_message"),
            }


def write_stages(writer: RecordWriter, results: list[dict[str, Any]]) -> list[str]:
    handles: dict[str, Any] = {}
    try:
        for name, row in stage_rows(results):
            if name not in handles:
                handles[name] = writer.path(f"stages/{name}.jsonl").open("w", encoding="utf-8")
            handles[name].write(dumps(row) + "\n")
    finally:
        for handle in handles.values():
            handle.close()
    return sorted(handles)


def index_files(index_version: str) -> list[str]:
    prefix = f"indexes/{index_version}/"
    return [row["path"] for row in db.rows(select(Artifact.path).where(Artifact.path.startswith(prefix)))]


# index_version → an index/ directory already written in this process (bulk migration reuses it by hard link).
_WRITTEN_INDEXES: dict[str, Path] = {}


def _reuse_index(writer: RecordWriter, index_version: str) -> bool:
    import os
    import shutil
    source = _WRITTEN_INDEXES.get(index_version)
    if source is None or not source.is_dir():
        return False
    for file in sorted(p for p in source.rglob("*") if p.is_file()):
        target = writer.path("index/" + file.relative_to(source).as_posix())
        try:
            os.link(file, target)
        except OSError:
            shutil.copyfile(file, target)
    return True


def write_index(writer: RecordWriter, index_version: str) -> dict[str, Any] | None:
    row = get_index_row(index_version)
    if row is None:
        return None
    info = {"index_version": index_version, "chunks": row.get("chunk_count"), "dim": row.get("embedding_dim")}
    if _reuse_index(writer, index_version):
        return info
    for path in index_files(index_version):
        writer.write_bytes("index/" + path.split("/", 2)[2], read_bytes(path))
    writer.write_json("index/index_version.json", {k: row[k] for k in ("index_version", "dataset_version", "pipeline",
                      "chunk_count", "embedding_dim", "git_commit_sha", "created_at")})
    if row.get("trace_id"):
        writer.write_jsonl("index/build_trace.jsonl", ({
            "seq": s["seq"], "stage": s["stage_name"], "operator": s.get("operator"), "status": s["status"],
            "duration_ms": s.get("duration_ms"), "cache_hit": s.get("cache_hit"), "config": s.get("config_snapshot"),
            "input": _resolve(s.get("input_reference")), "output": _resolve(s.get("output_reference")),
            "summary": (s.get("output_reference") or {}).get("summary") if isinstance(s.get("output_reference"), dict) else None,
            "error": s.get("error_message")} for s in load_stages(row["trace_id"])))
    _WRITTEN_INDEXES[index_version] = writer.dir / "index"
    return info


def dataset_bytes(experiment: dict[str, Any], dataset_file: Path | None = None) -> tuple[bytes | None, str | None]:
    """The exact cases the experiment evaluated as JSONL bytes, or (None, reason) when they cannot be recovered.
    Raw file bytes are kept when possible so `dataset.version` (a hash of the bytes) reproduces on replay."""
    from app.evaluation.dataset import load_dataset_path
    notes = experiment.get("notes") or {}
    candidates = [dataset_file] if dataset_file is not None else []
    candidates.append(eval_dir() / f"{experiment['dataset_name']}.jsonl")
    for path in candidates:
        if path.exists() and load_dataset_path(path)[1] == experiment["dataset_version"]:
            return path.read_bytes(), None
    cases = notes.get("remote_evaluation_cases") or (notes.get("remote_sync") or {}).get("evaluation_cases")
    if not cases and notes.get("questions"):
        cases = [{"question_id": f"q{n}", "question": q} for n, q in enumerate(notes["questions"], 1)]
    if cases:
        return "".join(dumps(case) + "\n" for case in cases).encode("utf-8"), None
    return None, f"데이터셋 원문을 찾을 수 없습니다: {experiment['dataset_name']} ({experiment['dataset_version']})"


def documents(index: dict[str, Any] | None, writer: RecordWriter) -> list[dict[str, Any]]:
    from app.core.parsing.pymupdf_parser import file_sha256
    from app.pipeline.offline import find_pdf
    manifest_path = writer.dir / "index" / "manifest.json"
    names = json.loads(manifest_path.read_text(encoding="utf-8")).get("documents", []) if manifest_path.exists() else []
    out = []
    for name in names:
        pdf = find_pdf(name)
        out.append({"file": name, **({"sha256": file_sha256(pdf)} if pdf else {})})
    return out


def export_experiment(exp_id: str, root: Path, *, agent: dict[str, Any] | None = None, title: str | None = None,
                      hypothesis: str | None = None, conclusion: str = "", parent: str | None = None,
                      code: tuple[dict[str, Any], str] | None = None, author: str | None = None,
                      source: dict[str, Any] | None = None, notes_md: str | None = None,
                      record_id: str | None = None, created_at: str | None = None,
                      dataset_file: Path | None = None, allow_incomplete: bool = False,
                      include_legacy_artifacts: bool = False) -> Manifest:
    experiment = get_experiment(exp_id)
    if experiment["status"] != "done" and not allow_incomplete:
        raise ValueError(f"완료된 실험만 기록으로 만들 수 있습니다 (현재 {experiment['status']}).")
    writer = RecordWriter(root, record_id)
    try:
        config_hash, config_error = PipelineConfig.from_yaml_str(experiment["config_yaml"]).config_hash(), None
    except ValueError as exc:  # a migrated experiment may use an operator that no longer exists
        if not allow_incomplete:
            raise
        config_hash, config_error = experiment.get("pipeline_config_hash"), str(exc).splitlines()[-1][:500]
    writer.write_text("config.yaml", experiment["config_yaml"])
    # Manual operator inputs must travel with the record, rather than depend on the server's DB.
    from app.storage import input_blobs
    raw_config = yaml.safe_load(experiment["config_yaml"])
    missing_inputs = []
    def write_inputs(value):
        if isinstance(value, dict):
            if isinstance(value.get("content_ref"), dict):
                ref = value["content_ref"]
                try:
                    writer.write_text(f"inputs/{ref['sha256']}.json", input_blobs.get(ref))
                except ValueError:
                    if not allow_incomplete:
                        raise
                    missing_inputs.append(ref["sha256"])
            for child in value.values():
                write_inputs(child)
        elif isinstance(value, list):
            for child in value:
                write_inputs(child)
    write_inputs(raw_config)
    if include_legacy_artifacts:
        writer.write_json("experiment.json", experiment)
        prefix = f"experiments/{exp_id}/"
        for row in db.rows(select(Artifact.path).where(Artifact.path.startswith(prefix))):
            writer.write_bytes("files/" + row["path"][len(prefix):], read_bytes(row["path"]))
    results = experiment_results(exp_id)
    writer.write_jsonl("results.jsonl", results)
    write_stages(writer, results)
    dataset, missing_reason = dataset_bytes(experiment, dataset_file)
    if dataset is not None:
        writer.write_bytes("dataset.jsonl", dataset)
    index = write_index(writer, experiment["index_version"]) if experiment.get("index_version") else None
    code_info, diff = code if code is not None else ({"commit": experiment.get("git_commit_sha"), "dirty": False}, "")
    if diff:
        writer.write_bytes("code.diff", diff.encode("utf-8"))
        code_info = {**code_info, "dirty": True, "diff_sha256": hashlib.sha256(diff.encode("utf-8")).hexdigest()}
    if notes_md:
        writer.write_text("notes.md", notes_md)
    opts = experiment.get("notes") or {}
    src = {"experiment_id": exp_id, **(source or {})}
    if missing_inputs:
        src["missing_inputs"] = sorted(set(missing_inputs))
    if experiment["status"] != "done":
        src["experiment_status"] = experiment["status"]
    if config_error:
        src["config_not_loadable"] = config_error
    if missing_reason:
        src["dataset_missing"] = missing_reason
    return writer.finish(
        kind="evaluation", title=title or experiment["name"], author=author or experiment.get("owner") or "local",
        created_at=created_at or experiment["created_at"], agent=agent, parent=parent,
        hypothesis=hypothesis if hypothesis is not None else (experiment.get("hypothesis") or experiment.get("purpose") or ""),
        conclusion=conclusion, code=code_info, config_hash=config_hash,
        dataset={"name": experiment["dataset_name"], "version": experiment["dataset_version"],
                 "cases": (sum(1 for line in dataset.splitlines() if line.strip()) if dataset is not None
                           else len({r["question_id"] for r in results}))},
        documents=documents(index, writer), index=index, generate=bool(opts.get("generate", True)),
        repeats=int(opts.get("repeats", 1)), environment=environment(), metrics=experiment.get("summary") or {},
        source=src, reproduce=["python", "-m", "lab", "run", "--replay", "."])
