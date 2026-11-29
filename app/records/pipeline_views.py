"""Read ranked candidates from replay traces without retaining their bodies or running operators."""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import ExitStack
from functools import lru_cache
import json
import re
from typing import NamedTuple

from app.records import question_map as qm, store
from app.records.files import iter_jsonl

# Exported rows start with this envelope. Other layouts use the full JSON decoder.
_ENVELOPE = re.compile(rb'^\s*\{\s*"question_id"\s*:\s*("(?:[^"\\]|\\.)*")\s*,\s*"repeat"\s*:\s*(\d+)\s*[,}]')
_LABEL = re.compile(r"\[(C\d+)\]")
_SKIP = {"document_processing", "query_processing", "query_embedding", "rag_pipeline", "llm_generation"}
_UNKNOWN = "기록되지 않음"
_RANK_BANDS = (("1", 1), ("2–3", 3), ("4–5", 5), ("6–10", 10), ("11–20", 20))
_BAND_KEYS = [key for key, _ in _RANK_BANDS] + ["21+", "miss"]


def _rank_band(rank):
    rank = int(rank)
    return next((key for key, upper in _RANK_BANDS if rank <= upper), "21+")


def _rank_bins(ranks, missing):
    bins = Counter(miss=missing)
    for rank, count in ranks.items():
        bins[_rank_band(rank)] += count
    return bins


@lru_cache(maxsize=128)
def _index(path):
    positions = defaultdict(list)
    with open(path, "rb") as stream:
        pos = number = 0
        for line in stream:
            if not line.isspace():
                prefix = _ENVELOPE.match(line)
                key = ((json.loads(prefix[1]), int(prefix[2])) if prefix else qm.identity(json.loads(line)))
                positions[key].append((number, pos))
                number += 1
            pos += len(line)
    return positions


def _read(stream, offset):
    stream.seek(offset)
    return json.loads(stream.readline())


class Trace(NamedTuple):
    name: str
    file: str
    seq: int
    kind: str
    branch: str = ""


def _kind(name, row):
    slot = (row.get("operator") or "").split(".")[0]
    if slot in {"retrieve", "fuse", "post", "context", "validate"}:
        return "citation" if slot == "validate" else slot
    if name.endswith("_retrieval"):
        return "retrieve"
    if name.endswith("_fusion"):
        return "fuse"
    if name == "context_assembly":
        return "context"
    if name == "citation_validation":
        return "citation"
    return "post"


@lru_cache(maxsize=128)
def _describe(name, file):
    first = next(iter_jsonl(file), {})
    if name == "saved_retrieval_candidates":
        return [Trace(name, file, first.get("seq", 0), "retrieve", branch)
                for branch, rows in (first.get("output") or {}).items() if isinstance(rows, list)]
    return [Trace(name, file, first.get("seq", 0), _kind(name, first))]


class Pipeline(NamedTuple):
    questions: qm.Sources
    traces: tuple[Trace, ...]
    chunks: str | None
    prompt: str | None


def sources(record):
    files = record["manifest"]["files"]
    def blob(name):
        return str(store.file_path(record["record_id"], name)) if name in files else None
    traces = []
    for path in files:
        if not path.startswith("stages/") or not path.endswith(".jsonl"):
            continue
        name = path[7:-6]
        if name.split("/")[-1] in _SKIP | {"prompt_construction"}:
            continue
        traces.extend(_describe(name, blob(path)))
    return Pipeline(qm.sources(record), tuple(sorted(traces, key=lambda t: t.seq)),
                    blob("index/chunks.jsonl"), blob("stages/prompt_construction.jsonl"))


@lru_cache(maxsize=6)
def _locations(path):
    return {r["chunk_id"]: (r.get("source_file"), r.get("pdf_pages") or [])
            for r in iter_jsonl(path)} if path else {}


def _candidates(rows, gold, chunks):
    matches = [[] for _ in gold]
    unknown = [None] * len(gold)
    if not isinstance(rows, list) or not gold:
        return matches, [0] * len(gold)
    for ordinal, raw in enumerate(rows, 1):
        hit = raw if isinstance(raw, dict) else {"chunk_id": raw}
        cid, source = hit.get("chunk_id"), hit.get("source_file")
        pages = hit.get("pdf_pages") or ([hit["pdf_page"]] if hit.get("pdf_page") else [])
        if cid and (not source or not pages):
            source, pages = _locations(chunks).get(cid, (source, pages))
        rank = hit.get("rank") or hit.get("final_rank") or ordinal
        for i, target in enumerate(gold):
            if target.chunk_id:
                found = cid == target.chunk_id
                identifiable = bool(cid)
            else:
                found = source == target.source_file and target.page in pages
                identifiable = bool(source and pages)
            if not identifiable:
                unknown[i] = rank if unknown[i] is None else min(unknown[i], rank)
            if found:
                matches[i].append({"rank": rank,
                                   "chunk_id": cid, "source_file": source, "page": target.page or next(iter(pages), None),
                                   "score": hit.get("score"), "labels": hit.get("labels", [])})
    return matches, unknown


def _citations(row, answer, fallback_labels):
    output = row.get("output") or {}
    validated = output.get("citations")
    labels = (row.get("input") or {}).get("labels") or fallback_labels()
    if isinstance(answer, str):
        used = list(dict.fromkeys(_LABEL.findall(answer)))
        if used and labels:
            by_chunk = {r.get("chunk_id"): r for r in validated or []}
            grouped = {}
            for label in used:
                cid = labels.get(label)
                key = cid or label
                item = grouped.setdefault(key, {**by_chunk.get(cid, {}), "chunk_id": cid, "labels": []})
                item["labels"].append(label)
            return list(grouped.values())
        if used and not isinstance(validated, list):
            return None
        if not used and not isinstance(validated, list):
            # Without validation a document/page citation may exist outside the label syntax.
            return [] if labels and not answer.strip() else None
    return validated


def _stage(name, kind, path, row_number, seq, rows, excluded, case, chunks):
    hits, unknown = _candidates(rows, case.gold, chunks)
    return {"key": name, "kind": kind, "path": path, "row": row_number, "seq": seq,
            "count": len(rows) if isinstance(rows, list) else None, "hits": hits, "unknown": unknown,
            "excluded": {e["chunk_id"]: e.get("reason") for e in excluded or ()
                         if isinstance(e, dict) and e.get("chunk_id")}}


def _project(stages, gold):
    parents, branches = [], []
    for stage in stages:
        kind = stage["kind"]
        if kind == "retrieve":
            upstream = []
            branches.append(stage)
        else:
            upstream = branches or parents
            branches = []
            parents = [stage]
        stage["parents"] = [s["key"] for s in upstream]
        points, lost_reasons = [], set()
        for i, hits in enumerate(stage["hits"]):
            if hits:
                point = dict(min(hits, key=lambda h: h["rank"]), state="found")
                if stage["unknown"][i] is not None and stage["unknown"][i] < point["rank"]:
                    point["earlier_unknown"] = True
                if kind == "citation":
                    point["labels"] = list(dict.fromkeys(label for h in hits for label in h["labels"]))
                points.append(point)
            elif stage["unknown"][i] is not None:
                points.append({"state": "unknown"})
            else:
                prior = {h["chunk_id"] for s in upstream for h in s["hits"][i]}
                if prior:
                    reasons = {stage["excluded"].get(cid) or _UNKNOWN for cid in prior}
                    if kind == "citation":
                        reasons = {"답변에 인용 없음"}
                    lost_reasons.update(re.sub(r"\([^()]*\)$", "", reason) for reason in reasons)
                    points.append({"state": "dropped", "reasons": sorted(reasons)})
                else:
                    points.append({"state": "miss"})
        stage["points"] = points
        ranks = [p["rank"] for p in points if p["state"] == "found"]
        first = min(ranks, default=None)
        stage["first"] = first if first and all(r is None or r >= first for r in stage["unknown"]) else None
        stage["retained"] = bool(ranks)
        stage["measured"] = bool(ranks or gold and all(p["state"] != "unknown" for p in points))
        stage["loss_measured"] = bool(upstream) and stage["measured"] and (
            any(s["retained"] for s in upstream) or all(s["measured"] for s in upstream))
        # A question contributes once even if multiple pages/candidates disappeared for different reasons.
        stage["loss"] = " + ".join(sorted(lost_reasons)) if lost_reasons and stage["measured"] and not ranks else None
    return [{k: v for k, v in s.items() if k not in {"hits", "unknown", "excluded"}} for s in stages]


def _matched_chunks(raw):
    """A scored anchor match identifies a chunk in this run, independently of page rank."""
    chunks = {}
    for field in ("retrieval_evidence_matches", "context_evidence_matches"):
        for unit in raw.get(field) or []:
            if unit.get("matched"):
                for hit in unit.get("records") or []:
                    if cid := hit.get("chunk_id"):
                        chunks[cid] = qm.Gold(hit.get("source_file") or "", None, cid)
    return tuple(chunks.values())


def _question(src, streams, key, case, basis=None):
    raw = _read(streams[src.questions.results], _index(src.questions.results)[key][0][1])
    out = raw["output"] if isinstance(raw.get("output"), dict) else {}
    answer = raw.get("final_answer") or raw.get("answer") or out.get("final_answer") or out.get("answer")
    if isinstance(answer, dict):
        answer = answer.get("text") or answer.get("answer") or answer.get("content")
    matched = _matched_chunks(raw) if basis is not None else ()
    if basis == "matched_chunks":
        case = qm.Case(case.item, matched)

    def labels():
        if "labels" in out:
            return out["labels"]
        if src.prompt and isinstance(answer, str) and _LABEL.search(answer):
            positions = _index(src.prompt).get(key)
            if positions:
                return (_read(streams[src.prompt], positions[0][1]).get("output") or {}).get("labels")

    stages = []
    for trace in src.traces:
        name = trace.name + ("/" + trace.branch if trace.branch else "")
        path = "stages/" + trace.name + ".jsonl"
        positions = _index(trace.file).get(key, ())
        for i, (number, offset) in enumerate(positions or [(None, None)]):
            row = _read(streams[trace.file], offset) if offset is not None else {}
            output = row.get("output") or {}
            if trace.kind == "citation":
                rows = _citations(row or {"output": out.get("validation") or {}}, answer, labels)
            elif trace.kind == "context":
                rows = output.get("included", output.get("context", out.get("context") if not row else None))
            elif trace.branch:
                rows = output.get(trace.branch)
            else:
                rows = output.get("results", output.get("fused", output.get("hits")))
            if row.get("error") or row.get("status") in {"failed", "error", "skipped"}:
                rows = None
            stages.append(_stage(name if not i else f"{name}#{i+1}", trace.kind, path, number,
                                 row.get("seq", trace.seq), rows, output.get("excluded"), case, src.chunks))
    stages.sort(key=lambda s: s["seq"])
    kinds = {s["kind"] for s in stages}
    if not kinds.intersection({"retrieve", "fuse", "post"}):
        branches = out.get("retrieval_stages") or {}
        saved = [_stage(name, "retrieve", None, None, -2, hits, [], case, src.chunks)
                 for name, hits in branches.items() if isinstance(hits, list)]
        stages[:0] = saved
        stages.insert(len(saved), _stage("retrieved", "result", None, None, -1, raw.get("retrieved", out.get("retrieval")),
                                [], case, src.chunks))
    if "context" not in kinds:
        index = next((i for i, s in enumerate(stages) if s["kind"] == "citation"), len(stages))
        stages.insert(index, _stage("context_assembly", "context", None, None, 10000, out.get("context"),
                                    out.get("excluded"), case, src.chunks))
    if "citation" not in kinds:
        rows = _citations({"output": out.get("validation") or {}}, answer, labels)
        stages.append(_stage("citation_validation", "citation", None, None, 10001, rows, [], case, src.chunks))
    return {"gold": [g._asdict() for g in case.gold], "matched_chunks": len(matched),
            "stages": _project(stages, case.gold)}


def _streams(stack, src):
    paths = {t.file for t in src.traces} | {src.questions.results}
    if src.prompt:
        paths.add(src.prompt)
    return {p: stack.enter_context(open(p, "rb")) for p in paths if p}


@lru_cache(maxsize=64)
def detail(src, key, basis="gold"):
    if basis not in {"gold", "matched_chunks"}:
        raise ValueError("지원하지 않는 근거 기준입니다.")
    case = qm.cases(src.questions).get(key)
    if not case:
        return {"gold": [], "stages": []}
    with ExitStack() as stack:
        return _question(src, _streams(stack, src), key, case, basis)


@lru_cache(maxsize=8)
def aggregate(src):
    cases = qm.cases(src.questions)
    by_stage, members = {}, defaultdict(list)
    with ExitStack() as stack:
        streams = _streams(stack, src)
        for key, case in cases.items():
            position = case.item["position"]
            for s in _question(src, streams, key, case)["stages"]:
                name, rank = s["key"], s["first"]
                item = by_stage.setdefault(name, {"key": name, "seq": s["seq"], "kind": s["kind"],
                    "parents": s["parents"], "recorded": 0, "measured": 0, "retained": 0,
                    "ranks": Counter(), "evidence_ranks": Counter(), "evidence_questions": Counter(),
                    "evidence_measured": 0, "evidence_missing": 0, "loss_measured": 0, "losses": Counter()})
                item["recorded"] += s["count"] is not None
                item["measured"] += s["measured"]
                item["loss_measured"] += s["loss_measured"]
                if s["retained"]:
                    item["retained"] += 1
                    members[name, "retained", "yes"].append(position)
                    if rank is not None and s["kind"] != "citation":
                        item["ranks"][rank] += 1
                        members[name, "stage_rank", str(rank)].append(position)
                if s["kind"] != "citation":
                    if s["measured"] and not s["retained"]:
                        members[name, "stage_rank", "miss"].append(position)
                    evidence = [p["rank"] for p in s["points"] if p["state"] == "found" and not p.get("earlier_unknown")]
                    item["evidence_measured"] += sum(p["state"] != "unknown" for p in s["points"])
                    missing = sum(p["state"] in {"miss", "dropped"} for p in s["points"])
                    if missing:
                        item["evidence_missing"] += missing
                        members[name, "evidence_rank", "miss"].append(position)
                    item["evidence_ranks"].update(evidence)
                    item["evidence_questions"].update(set(evidence))
                    for r in set(evidence):
                        members[name, "evidence_rank", str(r)].append(position)
                if s["loss"]:
                    item["losses"][s["loss"]] += 1
                    members[name, "loss", s["loss"]].append(position)
    ordered = sorted(by_stage.values(), key=lambda s: s["seq"])
    for stage in ordered:
        if stage["kind"] != "citation":
            stage["rank_bins"] = _rank_bins(stage["ranks"], stage["measured"] - stage["retained"])
            stage["evidence_bins"] = _rank_bins(stage["evidence_ranks"], stage["evidence_missing"])
    return {"total": len(cases), "labeled": sum(bool(c.gold) for c in cases.values()),
            "rank_bands": _BAND_KEYS, "stages": ordered}, members


def selected_positions(src, stage, facet, value):
    _, members = aggregate(src)
    if facet == "stage_loss" and value == "all":
        return {p for (name, field, _), positions in members.items()
                if name == stage and field == "loss" for p in positions}
    field = {"stage_band": "stage_rank", "evidence_band": "evidence_rank"}.get(facet)
    if field and value != "miss":
        return {p for (name, key, rank), positions in members.items()
                if name == stage and key == field and rank != "miss" and _rank_band(rank) == value
                for p in positions}
    return set(members.get((stage, field or facet, value), ()))
