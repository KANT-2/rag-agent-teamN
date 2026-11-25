#!/usr/bin/env python3
"""Read-only retrieval/context replay. Never embeds, generates, writes a DB or opens Qdrant.

External query vectors enable full exact-cosine Dense replay on either index.
Without them, only saved Dense candidates from the SAME index can be reused.
A baseline snapshot optionally restores its tokenizer/query detector/context selector;
all other baseline retrieval algorithms and settings are unchanged.

Example (all paths are explicit; output is a separate review artifact)::
  .venv/bin/python scripts/replay_retrieval.py --db validation/lab.sqlite3 \
    --history-db artifacts/prod/lab.sqlite3 --index idx_existing \
    --config-hash abc123 --cases data/eval/audit.jsonl \
    --query-vectors validation/query-vectors.json --output validation/replay

The evidence score tests source/page/literal anchors. It is not answer accuracy.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import time
from types import MethodType

os.environ["RAG_SKIP_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import yaml

from app.config import PipelineConfig, Step
from app.core.retrieval.bm25 import BM25Index
from app.core.retrieval import tokenizer
from app.evaluation.dataset import load_dataset_path
from app.evaluation.evidence import score_evidence
from app.observability.tracer import StageHandle
from app.operators import answer_ops, query_ops, retrieve_ops
from app.pipeline.index_store import IndexInfo, LoadedIndex
from app.pipeline.online import QueryContext, assemble_context, process_query, run_post, run_retrieval
from app.schemas.models import Chunk, SearchResult


def readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def artifact(conn, path, *, lines=False):
    row = conn.execute("SELECT payload FROM artifacts WHERE path=?", (path,)).fetchone()
    if row is None:
        raise ValueError(f"Missing saved artifact: {path}")
    value = bytes(row[0])
    if path.endswith(".npy"):
        return np.load(io.BytesIO(value), allow_pickle=False)
    return [json.loads(line) for line in value.decode().splitlines() if line.strip()] if lines else json.loads(value)


def load_index(conn, iv):
    row = conn.execute("SELECT pipeline,status FROM index_versions WHERE index_version=?", (iv,)).fetchone()
    if row is None or row["status"] != "ready":
        raise ValueError(f"Index is not ready: {iv}")
    pipe = json.loads(row["pipeline"])
    prefix = f"indexes/{iv}"
    units = [Chunk.model_validate(v) for v in artifact(conn, f"{prefix}/chunks.jsonl", lines=True)]
    reps = artifact(conn, f"{prefix}/repr.jsonl", lines=True)
    manifest = artifact(conn, f"{prefix}/vector_manifest.jsonl", lines=True)
    docs = artifact(conn, f"{prefix}/docs.jsonl", lines=True)
    vectors = artifact(conn, f"{prefix}/vectors.npy")
    rows = {(m["index"], m["chunk_id"]): m["vector_row"] for m in manifest}
    infos = {}
    for spec in pipe["indexes"]:
        pairs = [r for r in reps if r["index"] == spec["name"]]
        infos[spec["name"]] = IndexInfo(spec["name"], spec["level"],
            Step.model_validate(spec["embedder"]) if spec.get("embedder") else None,
            Step.model_validate(spec["represent"]), [r["chunk_id"] for r in pairs],
            [r["text"] for r in pairs], [rows.get((spec["name"], r["chunk_id"])) for r in pairs])
    idx = LoadedIndex(iv, units, {u.chunk_id: u for u in units}, pipe,
        {lv["name"]: lv.get("within") for lv in pipe["chunking"]["levels"]}, infos,
        sorted({m for u in units for m in u.applicable_models}), {d["document_id"]: d["text"] for d in docs})
    idx._replay_vectors = vectors
    idx._replay_tokens = {}
    idx._replay_bm25 = {}
    idx._replay_tokenize = tokenizer.tokenize_many
    idx._replay_revision = "current"

    def bm25(self, index, mode="kiwi", k1=1.5, b=0.75, idf="lucene", *, tokenize_many_fn=None):
        token_key = (self._replay_revision, index, mode, tokenize_many_fn)
        if token_key not in self._replay_tokens:
            self._replay_tokens[token_key] = (tokenize_many_fn or self._replay_tokenize)(self.indexes[index].texts, mode)
        key = (*token_key, k1, b, idf)
        if key not in self._replay_bm25:
            self._replay_bm25[key] = BM25Index(self.indexes[index].chunk_ids, self._replay_tokens[token_key],
                                            k1=k1, b=b, idf_variant=idf)
        return self._replay_bm25[key]

    idx.bm25 = MethodType(bm25, idx)
    return idx


class MemoryTracer:
    def __init__(self):
        self.stages = []

    @contextmanager
    def stage(self, name, input=None, config=None, after=None, operator=None):
        handle = StageHandle("")
        handle.after = list(after or [])
        t = time.perf_counter()
        try:
            yield handle
        finally:
            self.stages.append({"stage_name": name, "operator": operator, "input": input,
                "config": config.model_dump() if hasattr(config, "model_dump") else config,
                "output": handle.output, "summary": handle.summary,
                "duration_ms": (time.perf_counter() - t) * 1000})


class ReplayContext(QueryContext):
    def __init__(self, cfg, idx, question, vectors, saved=None):
        super().__init__(cfg, idx, MemoryTracer(), question)
        self.replay_vectors, self.saved = vectors, saved

    def query_embedding_key(self, index):
        return f"read-only-replay:{index}:{self.query.normalized}"

    def query_vector(self, index):
        if self.replay_vectors is None:
            return np.empty(0)  # Sentinel: vector_search uses saved candidates, never computes an embedding.
        step, text = self.query_embedding_input(index)
        if step.op != "openai" or step.params.get("model") != self.replay_vectors["model"]:
            raise ValueError("Saved query embedding model does not match index embedding model")
        vector = self.replay_vectors["by_text"].get(text)
        if vector is None:
            raise ValueError("No saved vector for the exact normalized/prefixed query text")
        if len(vector) != self.idx._replay_vectors.shape[1]:
            raise ValueError("Query/index embedding dimensions differ")
        return vector

    def vector_search(self, index, qv, k, exact):
        allowed = self.allowed_positions(index)
        info = self.idx.indexes[index]
        if self.replay_vectors is None:
            if not self.saved or self.saved["index_version"] != self.idx.index_version:
                raise ValueError("Saved Dense candidates can only replay the identical index")
            candidates = self.saved.get("retrieval_stages", {}).get("dense")
            if candidates is None:
                candidates = self.saved.get("retrieval_stages", {}).get(f"dense:{index}")
            if candidates is None:
                raise ValueError("No full saved Dense candidate list for this query/index")
            declared = [r.params.get("top_k") or stage.top_k for stage in PipelineConfig.model_validate(self.saved["config"]).retrieval
                        for r in stage.retrievers if r.op == "dense" and r.params.get("index") == index]
            if not declared or k > max(declared):
                raise ValueError("Requested Dense pool exceeds the saved candidate pool")
            hits = [h for h in candidates if h["chunk_id"] in info.position
                    and (allowed is None or info.position[h["chunk_id"]] in allowed)][:k]
            return [{"chunk_id": h["chunk_id"], "score": h["score"], "vector_row": h.get("vector_row")} for h in hits], {
                "mode": "saved_candidates_only", "saved_count": len(candidates), "top_k": k}
        positions = [i for i, row in enumerate(info.rows) if row is not None and (allowed is None or i in allowed)]
        rows = [info.rows[i] for i in positions]
        matrix = self.idx._replay_vectors[rows]
        norms = np.linalg.norm(matrix, axis=1) * np.linalg.norm(qv)
        scores = np.divide(matrix @ qv, norms, out=np.zeros(len(rows)), where=norms != 0)
        ranked = sorted(zip(positions, rows, scores), key=lambda x: (-float(x[2]), x[1]))[:k]
        return [{"chunk_id": info.chunk_ids[i], "score": float(score), "vector_row": row} for i, row, score in ranked], {
            "mode": "saved_query_vector_exact_cosine", "points": len(positions), "top_k": k}


def load_snapshot(root):
    if root is None:
        return None
    modules = {}
    for key, relative in [("models", "app/core/parsing/models_detect.py"),
                          ("tokenizer", "app/core/retrieval/tokenizer.py"),
                          ("context", "app/core/generation/context.py")]:
        spec = importlib.util.spec_from_file_location(f"replay_snapshot_{key}", root / relative)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules[key] = module
    modules["tokenizer"].QUERY_MODEL_RE = modules["models"].QUERY_MODEL_RE
    modules["tokenizer"].canonical_model = modules["models"].canonical_model
    modules["tokenizer"]._kiwi = tokenizer._kiwi  # Same installed model, no extra loading/download.
    return modules


@contextmanager
def implementation(idx, snapshot):
    previous = retrieve_ops.tokenize, query_ops.find_models_in_query, answer_ops.assemble_context
    if snapshot:
        retrieve_ops.tokenize = snapshot["tokenizer"].tokenize
        query_ops.find_models_in_query = snapshot["models"].find_models_in_query
        answer_ops.assemble_context = snapshot["context"].assemble_context
        idx._replay_tokenize, idx._replay_revision = snapshot["tokenizer"].tokenize_many, "snapshot"
    else:
        idx._replay_tokenize, idx._replay_revision = tokenizer.tokenize_many, "current"
    try:
        yield
    finally:
        retrieve_ops.tokenize, query_ops.find_models_in_query, answer_ops.assemble_context = previous
        idx._replay_tokenize, idx._replay_revision = tokenizer.tokenize_many, "current"


def variants(base, candidate_index):
    out = {"baseline": base.model_copy(deep=True)}
    for name, mmr_lambda, clauses in [("pool40_context10", None, False),
                                    ("pool40_mmr085_context10", 0.85, False),
                                    ("pool40_clauses_context10", None, True)]:
        data = base.model_dump()
        data.update(candidate_index.pipeline)
        data["retrieval"][-1]["top_k"] = 40
        data["post"] = [s for s in data["post"] if s["op"] != "mmr"]
        if mmr_lambda is not None:
            data["post"].append({"op": "mmr", "params": {"lambda_": mmr_lambda}})
        data["context"]["params"]["top_k"] = 10
        if clauses:
            for retriever in data["retrieval"][-1]["retrievers"]:
                if retriever["op"] == "bm25":
                    retriever["params"].update(split_clauses=True, model_terms="filter_only")
            fuse = data["retrieval"][-1].get("fuse")
            if fuse and fuse["op"] == "rrf":
                fuse["params"]["preserve_clause_hits"] = True
            data["post"].append({"op": "clause_coverage", "params": {"max_promotions": 3}})
        out[name] = PipelineConfig.model_validate(data)
    for cfg in out.values():
        cfg.cache.enabled = False
    return out


def saved_run(conn, question, index_version=None, config_hash=None):
    sql, values = "SELECT result_path FROM runs WHERE question=? AND status='ok'", [question]
    if index_version:
        sql += " AND index_version=?"
        values.append(index_version)
    if config_hash:
        sql += " AND pipeline_config_hash=?"
        values.append(config_hash)
    rows = conn.execute(sql + " ORDER BY created_at DESC", values)
    for row in rows:
        result = artifact(conn, row["result_path"])
        if result.get("config", {}).get("generation", {}).get("op") != "mock":
            return result
    return None


def summarize(rows):
    valid = [r for r in rows if "error" not in r]
    units = sum(r["context_score"]["n_evidence_units"] for r in valid)
    matched = sum(r["context_score"]["n_matched_evidence_units"] for r in valid)
    evaluated = [r for r in valid if r["context_score"]["evidence_complete"] is not None]
    full = [r for r in evaluated if r["corpus_answerability"] == "full"]
    return {"n_cases": len(rows), "n_errors": len(rows) - len(valid), "n_cases_with_units": len(evaluated),
        "n_complete": sum(r["context_score"]["evidence_complete"] for r in evaluated),
        "full_answer_cases": len(full), "full_answer_complete": sum(r["context_score"]["evidence_complete"] for r in full),
        "evidence_units": units, "matched_units": matched, "micro_unit_recall": matched / units if units else None,
        "mean_context_approx_tokens": float(np.mean([r["context_tokens"] for r in valid])) if valid else None,
        "retrieval_context_cpu_p50_ms": float(np.median([r["replay_ms"] for r in valid])) if valid else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--history-db", type=Path)
    parser.add_argument("--index", required=True)
    parser.add_argument("--candidate-index")
    parser.add_argument("--config-hash")
    parser.add_argument("--baseline-config", type=Path)
    parser.add_argument("--baseline-snapshot", type=Path)
    parser.add_argument("--cases", type=Path, action="append", required=True)
    parser.add_argument("--query-vectors", type=Path)
    parser.add_argument("--candidate", action="append", default=[], help="NAME=configuration.yaml (in addition to default variants)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.baseline_config and not args.config_hash:
        parser.error("--baseline-config or --config-hash is required")
    conn = readonly(args.db)
    history = readonly(args.history_db or args.db)
    # Keep even accidental app storage access isolated. Refuse all outbound sockets.
    scratch = tempfile.TemporaryDirectory(prefix="rag-replay-")
    os.environ["RAG_ARTIFACT_DIR"] = scratch.name
    os.environ["RAG_DB_PATH"] = str(Path(scratch.name) / "unused.sqlite3")
    def no_network(*args, **kwargs):
        raise RuntimeError("Network disabled: retrieval replay must not call an embedding/LLM service")
    socket.socket.connect = no_network
    socket.create_connection = no_network
    if args.baseline_config:
        base = PipelineConfig.model_validate(yaml.safe_load(args.baseline_config.read_text()))
    else:
        row = history.execute("SELECT result_path FROM runs WHERE pipeline_config_hash=? ORDER BY created_at DESC LIMIT 1",
                              (args.config_hash,)).fetchone()
        if not row:
            raise ValueError("No saved run with the requested baseline configuration")
        base = PipelineConfig.model_validate(artifact(history, row[0])["config"])
    base_index = load_index(conn, args.index)
    candidate_index = load_index(conn, args.candidate_index) if args.candidate_index and args.candidate_index != args.index else base_index
    configs = variants(base, candidate_index)
    for item in args.candidate:
        name, path = item.split("=", 1)
        if name in configs or not name.replace("_", "").replace("-", "").isalnum():
            raise ValueError("Candidate names must be unique simple identifiers")
        cfg = PipelineConfig.model_validate(yaml.safe_load(Path(path).read_text()))
        cfg.cache.enabled = False
        configs[name] = cfg
    cases, datasets = [], []
    for path in args.cases:
        loaded, version = load_dataset_path(path)
        cases.extend(loaded)
        datasets.append({"path": str(path), "version": version, "n": len(loaded)})
    if len({c.question_id for c in cases}) != len(cases):
        raise ValueError("Question IDs overlap between input datasets")
    vectors = None
    if args.query_vectors:
        data = json.loads(args.query_vectors.read_text())
        vectors = {"model": data["model"], "dim": data["dim"], "by_text": {}}
        for q in data["queries"]:
            vector = np.asarray(q["vector"], dtype=np.float32)
            if vector.ndim != 1 or len(vector) != data["dim"] or not np.isfinite(vector).all():
                raise ValueError("Invalid saved query vector")
            text = q.get("normalized", q["question"])
            if text in vectors["by_text"] and not np.array_equal(vector, vectors["by_text"][text]):
                raise ValueError("Conflicting vectors for the same query text")
            vectors["by_text"][text] = vector
    snapshot = load_snapshot(args.baseline_snapshot)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "configs").mkdir(exist_ok=True)
    report = {"datasets": datasets, "dense_mode": "full_exact_cosine_saved_query_vectors" if vectors else "saved_dense_candidates_only",
        "baseline_index": base_index.index_version, "candidate_index": candidate_index.index_version,
        "baseline_implementation": str(args.baseline_snapshot) if snapshot else "current code with baseline settings",
        "limitations": ["No answer generation: anchor presence is not answer correctness or model/row binding.",
                        "Selected historical failure cohort plus separately labelled controls, not a random holdout.",
                        "CPU replay timings exclude query embedding, HTTP, Qdrant loading and LLM generation.",
                        "Exact cosine may differ from an approximate vector index at near ties."], "variants": {}}
    for name, cfg in configs.items():
        idx = base_index if name == "baseline" else candidate_index
        with implementation(idx, snapshot if name == "baseline" else None):
            warm = time.perf_counter()
            for stage in cfg.retrieval:
                for step in stage.retrievers:
                    if step.op == "bm25":
                        p = retrieve_ops.BM25Params.model_validate(step.params)
                        retrieve_ops._load_bm25(p, idx)
            warm_ms = (time.perf_counter() - warm) * 1000
            rows = []
            for case in cases:
                row = {"question_id": case.question_id, "question": case.question,
                       "cohort": case.cohort, "corpus_answerability": case.corpus_answerability}
                saved = saved_run(history, case.question, idx.index_version) if vectors is None else None
                try:
                    ctx = ReplayContext(cfg, idx, case.question, vectors, saved)
                    t = time.perf_counter()
                    process_query(ctx)
                    hits, extra, after = run_retrieval(ctx)
                    before_post = list(hits)
                    hits, after = run_post(ctx, hits, after)
                    records, excluded = assemble_context(ctx, hits, [after])
                    elapsed = (time.perf_counter() - t) * 1000
                    row.update(replay_ms=elapsed, retrieval_score=score_evidence(before_post, case.gold_evidence_units),
                        post_score=score_evidence(hits, case.gold_evidence_units), context_score=score_evidence(records, case.gold_evidence_units),
                        context_tokens=sum(c.token_count for c in records), context=[c.model_dump() for c in records],
                        excluded=[e.model_dump() for e in excluded], stages=ctx.tracer.stages)
                except Exception as exc:
                    row["error"] = f"{type(exc).__name__}: {exc}"
                rows.append(row)
            grouped = {cohort: summarize([r for r in rows if r["cohort"] == cohort]) for cohort in sorted({r["cohort"] for r in rows})}
            entry = {"index_version": idx.index_version, "config_hash": cfg.config_hash(), "warmup_ms": warm_ms,
                     "summary": summarize(rows), "by_cohort": grouped, "cases": rows}
            report["variants"][name] = entry
            (args.output / "configs" / f"{name}.yaml").write_text(yaml.safe_dump(cfg.model_dump(), allow_unicode=True, sort_keys=False))
            print(json.dumps({"variant": name, **entry["summary"]}, ensure_ascii=False), flush=True)
    baseline = {r["question_id"]: r for r in report["variants"]["baseline"]["cases"] if "error" not in r}
    for name, entry in report["variants"].items():
        entry["unit_changes_from_baseline"] = {"improved": [], "regressed": []}
        for row in entry["cases"]:
            if row["question_id"] not in baseline or "error" in row:
                continue
            before = baseline[row["question_id"]]["context_score"]["n_matched_evidence_units"]
            after = row["context_score"]["n_matched_evidence_units"]
            if before != after:
                entry["unit_changes_from_baseline"]["improved" if after > before else "regressed"].append(row["question_id"])
    path = args.output / "report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({"report": str(path), "network_calls": 0, "database_writes": 0}, ensure_ascii=False))
    conn.close()
    history.close()
    scratch.cleanup()


if __name__ == "__main__":
    main()
