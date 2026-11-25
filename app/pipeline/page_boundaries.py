"""Persist source page boundaries and form page-specific citation contexts.

Retrieval chunks remain unchanged. A citation slice is made only when its text
aligns exactly with the saved document stream. Legacy boundaries come only from
that index's own immutable work/parse lineage; missing or changed sources stay
unresolved rather than assigning the first page.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlalchemy import select

from app.config import ChunkingSpec
from app.core.chunking.chunkers import approx_token_count
from app.core.chunking.stream import DocStream
from app.pipeline.document_stream import document_stream
from app.schemas.models import Chunk, ContextRecord, Document, DocumentPage
from app.storage import db
from app.storage.artifacts import read_json, read_jsonl
from app.storage.models import Artifact, StageTrace, WorkOutput

if TYPE_CHECKING:
    from app.pipeline.index_store import LoadedIndex


@dataclass(frozen=True)
class PageBoundary:
    pdf_page: int
    start: int
    end: int
    printed_page: str | None = None


def stream_document(stream: DocStream) -> dict[str, Any]:
    """Serialize text and its physical-page coordinates together."""
    labels = {segment.pdf_page: segment.printed_page for segment in stream.segments}
    return {"document_id": stream.document.document_id, "source_file": stream.document.source_file,
            "text": stream.text, "page_starts": dict(stream.page_starts), "page_labels": labels}


def _boundaries(document: dict) -> tuple[PageBoundary, ...]:
    text, starts = document.get("text"), document.get("page_starts")
    if not isinstance(text, str) or not isinstance(starts, dict) or not starts:
        return ()
    try:
        pairs = [(int(page), start) for page, start in starts.items()]
    except (TypeError, ValueError):
        return ()
    if (len({page for page, _ in pairs}) != len(pairs)
            or any(page < 1 or type(start) is not int or not 0 <= start < len(text) for page, start in pairs)):
        return ()
    ordered = sorted(pairs, key=lambda pair: pair[1])
    if ordered[0][1] != 0 or len({start for _, start in ordered}) != len(ordered):
        return ()
    labels = document.get("page_labels") or {}
    if not isinstance(labels, dict):
        return ()
    result = []
    for index, (page, start) in enumerate(ordered):
        label = labels.get(page, labels.get(str(page)))
        if label is not None and not isinstance(label, str):
            return ()
        end = ordered[index + 1][1] if index + 1 < len(ordered) else len(text)
        result.append(PageBoundary(page, start, end, label))
    return tuple(result)


def _same_documents(saved: list[dict], candidates: list[dict]) -> bool:
    """All document identities and complete texts must agree, not a fuzzy match."""
    if not all(isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
               for rows in (saved, candidates)):
        return False
    def identity(rows):
        return {(row.get("document_id"), row.get("source_file")): row.get("text") for row in rows}
    left, right = identity(saved), identity(candidates)
    return len(left) == len(saved) == len(right) == len(candidates) and left == right


def _rebuild_documents(saved: list[dict], parsed: dict | None, spec: ChunkingSpec) -> list[dict] | None:
    if not parsed or not isinstance(parsed.get("documents"), list) or not isinstance(parsed.get("rows"), list):
        return None
    try:
        documents = []
        for raw in parsed["documents"]:
            document = Document.model_validate(raw)
            pages = [DocumentPage.model_validate(row) for row in parsed["rows"]
                     if row.get("source_file") == document.source_file]
            if (not pages or len({page.pdf_page for page in pages}) != len(pages)
                    or any(page.document_id != document.document_id for page in pages)):
                return None
            documents.append(stream_document(document_stream(document, pages, spec)))
    except (ValidationError, KeyError, TypeError, ValueError):
        return None
    return documents if _same_documents(saved, documents) else None


def preserve_page_boundaries(documents: list[dict], parsed: dict | None,
                             spec: ChunkingSpec) -> list[dict]:
    """Enrich old prepared chunks without changing text or silently reparsing PDFs."""
    result = [dict(document) for document in documents]
    if all(_boundaries(document) and "page_labels" in document for document in result):
        return result
    rebuilt = _rebuild_documents(result, parsed, spec)
    if rebuilt is not None:
        by_id = {document["document_id"]: document for document in rebuilt}
        return [{**document, **by_id[document["document_id"]]} for document in result]
    return result


def _same_units(units: list[Chunk], rows: list[dict]) -> bool:
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return False
    fields = ("chunk_id", "document_id", "source_file", "pdf_pages", "char_start", "char_end", "text", "level", "parent_id")
    def selected(row):
        return {key: row.get(key) for key in fields}
    saved = {unit.chunk_id: selected(unit.model_dump()) for unit in units}
    candidate = {row.get("chunk_id"): selected(row) for row in rows}
    return len(saved) == len(units) == len(candidate) == len(rows) and saved == candidate


def _work_documents(index: dict, documents: list[dict], units: list[Chunk], spec: ChunkingSpec) -> list[dict] | None:
    work_id = index.get("work_id")
    if not work_id:
        return None
    # Follow the embed result that names this index, never the work's current outputs.
    embeds = db.rows(select(WorkOutput.inputs).where(
        WorkOutput.work_id == work_id, WorkOutput.stage == "embed",
        WorkOutput.payload["index_version"].as_string() == index["index_version"]))
    for embed in embeds:
        chunking_id = (embed.get("inputs") or {}).get("chunking")
        if not chunking_id:
            continue
        chunked = db.row(select(WorkOutput.config, WorkOutput.payload, WorkOutput.inputs).where(
            WorkOutput.work_id == work_id, WorkOutput.stage == "chunking", WorkOutput.attempt_id == chunking_id))
        if not chunked:
            continue
        try:
            if ChunkingSpec.model_validate(chunked["config"]).model_dump() != spec.model_dump():
                continue
        except (ValidationError, TypeError, ValueError):
            continue
        payload = chunked["payload"]
        candidates = payload.get("documents", [])
        if not _same_documents(documents, candidates) or not _same_units(units, payload.get("rows", [])):
            continue
        parse_id = (chunked.get("inputs") or {}).get("parse")
        parsed = db.row(select(WorkOutput.payload).where(
            WorkOutput.work_id == work_id, WorkOutput.stage == "parse", WorkOutput.attempt_id == parse_id)) if parse_id else None
        return preserve_page_boundaries(candidates, parsed["payload"] if parsed else None, spec)
    return None


def _reference_payload(reference: Any) -> dict | None:
    if not isinstance(reference, dict):
        return None
    value = reference.get("inline")
    if value is None and isinstance(reference.get("artifact"), str):
        try:
            value = read_json(reference["artifact"])
        except (FileNotFoundError, ValueError):
            return None
    return value if isinstance(value, dict) else None


def _archived_documents(index: dict, documents: list[dict], spec: ChunkingSpec) -> list[dict] | None:
    if not index.get("trace_id"):
        return None
    parsed: dict = {"documents": [], "rows": []}
    traces = db.rows(select(StageTrace.output_reference).where(
        StageTrace.trace_id == index["trace_id"], StageTrace.stage_name == "pdf_parsing").order_by(StageTrace.seq))
    for trace in traces:
        output = _reference_payload(trace["output_reference"])
        if not output or not isinstance(output.get("document"), dict) or not isinstance(output.get("artifact"), str):
            continue
        path = output["artifact"]
        # The trace must refer to a parsed artifact with the same work ownership.
        if not path.startswith("parsed/") or not path.endswith(".jsonl"):
            continue
        owner_clause = Artifact.work_id.is_(None) if index.get("work_id") is None else Artifact.work_id == index["work_id"]
        if db.scalar(select(Artifact.path).where(Artifact.path == path, owner_clause)) is None:
            continue
        parsed["documents"].append(output["document"])
        parsed["rows"].extend(read_jsonl(path))
    return _rebuild_documents(documents, parsed, spec)


def load_page_boundaries(index: dict, documents: list[dict], units: list[Chunk]) -> dict[str, tuple[PageBoundary, ...]]:
    """Read-only resolution. No fallback scans unrelated works or source versions."""
    result = {document["document_id"]: bounds for document in documents if (bounds := _boundaries(document))}
    if len(result) == len(documents):
        return result
    try:
        spec = ChunkingSpec.model_validate(index["pipeline"]["chunking"])
        restored = _work_documents(index, documents, units, spec)
        if restored is None:
            restored = _archived_documents(index, documents, spec)
    except (ValidationError, KeyError, TypeError, ValueError, FileNotFoundError):
        return result
    for document in restored or []:
        if bounds := _boundaries(document):
            result.setdefault(document["document_id"], bounds)
    return result


def _aligned_span(record: ContextRecord, text: str) -> tuple[int, int, bool] | None:
    start, end = record.char_start, record.char_end
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        return None
    original = text[start:end]
    content = original.strip()
    start += len(original) - len(original.lstrip())
    if record.text == content:
        return start, start + len(content), False
    # The known post-expansion truncation format adds one ellipsis to an exact prefix.
    # Do not search for a substring: repeated passages must retain their own offsets.
    if record.text.endswith("…") and record.text[:-1] and content.startswith(record.text[:-1]):
        return start, start + len(record.text) - 1, True
    return None


def split_page_contexts(records: list[ContextRecord], idx: "LoadedIndex") -> list[ContextRecord]:
    """Split selected multi-page evidence by exact saved offsets; keep others intact.

    This runs after retrieval/count/token-budget selection. It never drops a
    selected evidence span or creates an embedding/index unit. Ambiguous legacy
    records remain multi-page so the validator can report unresolved attribution.
    """
    output: list[ContextRecord] = []
    used_ids = {record.chunk_id for record in records}
    for record in records:
        if len(record.pdf_pages) <= 1:
            output.append(record)  # Preserve historical single-page prompt bytes.
            continue
        doc_id = getattr(idx, "source_documents", {}).get(record.source_file)
        text = idx.docs.get(doc_id) if doc_id is not None else None
        boundaries = getattr(idx, "page_boundaries", {}).get(doc_id, ())
        aligned = _aligned_span(record, text) if text is not None and boundaries else None
        if aligned is None:
            output.append(record)
            continue
        start, end, ellipsis = aligned
        pieces = []
        for page in boundaries:
            a, b = max(start, page.start), min(end, page.end)
            if b <= a:
                continue
            original = text[a:b]
            part = original.strip()
            if not part:
                continue
            a += len(original) - len(original.lstrip())
            b = a + len(part)
            pieces.append((page, a, b, part))
        if not pieces or any(page.pdf_page not in record.pdf_pages for page, *_ in pieces):
            output.append(record)
            continue
        for position, (page, a, b, part) in enumerate(pieces):
            if ellipsis and position == len(pieces) - 1:
                part += "…"
            base = f"{record.chunk_id}#pdf-{page.pdf_page}-{a}-{b}"
            cid, suffix = base, 1
            while cid in used_ids:
                cid, suffix = f"{base}#{suffix}", suffix + 1
            used_ids.add(cid)
            output.append(record.model_copy(update={
                "chunk_id": cid, "pdf_pages": [page.pdf_page],
                "printed_pages": [page.printed_page] if page.printed_page is not None else [],
                "text": part, "token_count": approx_token_count(part), "char_start": a, "char_end": b,
                "citation_source_chunk_id": record.chunk_id,
                "expanded_from": list(dict.fromkeys([*record.expanded_from, record.chunk_id])),
            }))
    return output
