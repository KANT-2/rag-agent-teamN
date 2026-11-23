"""Run one RAG step using the current outputs of a hands-on work session."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np

from app.config import PipelineConfig, Step, get_settings
from app.core.chunking.levels import build_levels, level_stats
from app.core.chunking.stream import build_stream
from app.core.parsing.pdf_assets import parsed_pdf_rows
from app.core.validation.citations import render_sources
from app.experiments import stages
from app.observability.tracer import Tracer
from app.pipeline import online
from app.pipeline.index_store import load_index
from app.pipeline.offline import PreparedChunks, build_index, dataset_version, parse_cached
from app.pipeline.presets import default_online
from app.schemas.models import Chunk, ContextRecord, Document, DocumentPage, SearchQuery, SearchResult
from app.storage.artifacts import write_jsonl


DEPENDENCIES = {
    "parse": (), "chunking": ("parse",), "embed": ("chunking",), "query": ("embed",),
    "query_embedding": ("query",), "dense": ("query_embedding",), "bm25": ("query",),
    "fusion": ("dense", "bm25"), "rerank": ("fusion",), "context": ("rerank",),
    "prompt": ("context",), "generation": ("prompt",), "validation": ("generation",),
}


def pipeline_config(base: PipelineConfig, configs: dict) -> PipelineConfig:
    data = base.model_dump()
    data.update(mode="rag", parse=configs["parse"], chunking=configs["chunking"])
    index = data["indexes"][-1]
    index["level"] = data["chunking"]["levels"][-1]["name"]
    index["embedder"] = configs["embed"]
    data["indexes"] = [index]
    data.update(default_online(data))
    # Each searcher is edited and executed independently.
    online_settings = {key: configs[key] for key in stages.ONLINE if key not in ("dense", "bm25", "fusion")}
    return PipelineConfig.model_validate(stages.apply(data, online_settings))


def source_pdf(work: dict) -> Path:
    pdf = get_settings().pdf_dir / work["source_file"]
    if not pdf.is_file() or dataset_version([pdf]) != work["source_version"]:
        raise ValueError("원본 PDF가 바뀌었습니다. 새 작업에서 다시 시작하세요.")
    return pdf


class StepExecution:
    def __init__(self, cfg: PipelineConfig, configs: dict, work: dict, read: Callable[[str], dict],
                 tracer: Tracer, key: str | None, attempt_id: str,
                 progress: Callable[[str, int | None, int | None], None]):
        self.cfg = cfg
        self.configs = configs
        self.work = work
        self.read = read
        self.tracer = tracer
        self.key = key
        self.attempt_id = attempt_id
        self.progress = progress

    def parse(self) -> tuple[dict, dict]:
        pdf = source_pdf(self.work)
        self.progress("PDF에서 본문과 표를 추출하는 중", 0, 2)
        with self.tracer.stage("pdf_parsing", input={"file": pdf.name}, config=self.cfg.parse) as trace:
            document, pages = parse_cached(pdf, self.cfg, trace)
            self.progress(f"추출한 {len(pages)}쪽의 산출물을 저장하는 중", 1, 2)
            artifact = f"parsed/{document.document_id}__{self.attempt_id}.jsonl"
            options = {key: self.cfg.parse.params.get(key, True) for key in ("extract_links", "extract_images")}
            write_jsonl(artifact, parsed_pdf_rows(pdf, pages, **options))
            trace.artifacts.append(artifact)
            trace.summary = {"pages": len(pages), "failed_pages": [p.pdf_page for p in pages if p.errors]}
            trace.output = {"artifact": artifact}
        return ({**trace.summary, "artifact": artifact}, {"document": document.model_dump(), "rows": pages})

    def chunking(self) -> tuple[dict, dict]:
        result = self.read("parse")
        document = Document.model_validate(result["document"])
        pages = [DocumentPage.model_validate(row) for row in result["rows"]]
        stream = build_stream(document, pages, skip_front_matter=self.cfg.chunking.skip_front_matter)
        legacy = self.cfg.legacy_index()
        units = build_levels(stream, self.cfg.chunking, legacy.chunk if legacy else None)
        return ({"chunks": len(units), "levels": level_stats(units)},
                {"rows": units, "page_starts": stream.page_starts,
                 "document": {"document_id": document.document_id,
                                           "source_file": document.source_file, "text": stream.text}})

    def embed(self) -> tuple[dict, dict]:
        pdf = source_pdf(self.work)
        data = self.read("chunking")
        output_id = self.work["state"]["outputs"]["chunking"]
        prepared = PreparedChunks(output_id, self.work["source_version"],
                                  [Chunk.model_validate(row) for row in data["rows"]], data["document"])
        if not any(unit.level == self.cfg.indexes[-1].level for unit in prepared.units):
            raise ValueError("색인에 쓸 청크가 없습니다. 청킹 설정을 바꿔 다시 실행하세요.")
        index = build_index(self.cfg, self.work["owner"], [pdf], progress=lambda message: self.progress(message, None, None),
                            openai_api_key=self.key, prepared=prepared, work_id=self.work["work_id"])
        prefix = f"indexes/{index.index_version}"
        return ({"index_version": index.index_version, "chunks": index.chunk_count, "vector_dimension": index.embedding_dim,
                 "artifact": f"{prefix}/vectors.npy"},
                {"index_version": index.index_version, "index_trace_id": index.trace_id})

    def context(self, *, processed: bool = True) -> online.QueryContext:
        idx = load_index(self.read("embed")["index_version"])
        ctx = online.QueryContext(self.cfg, idx, self.tracer, self.work["question"], self.key)
        if processed:
            ctx.query = SearchQuery.model_validate(self.read("query")["query"])
        return ctx

    def query(self) -> tuple[dict, dict]:
        query = online.process_query(self.context(processed=False))
        if not query.normalized:
            raise ValueError("처리한 질문이 비어 있습니다. 질문 처리 규칙을 확인하세요.")
        return ({"normalized": query.normalized, "detected_models": query.detected_models},
                {"query": query.model_dump()})

    def query_embedding(self) -> tuple[dict, dict]:
        ctx = self.context()
        index = ctx.idx.primary_index()
        vector = ctx.query_vector(index)
        return ({"model": ctx.idx.indexes[index].embedder.op, "dimension": int(vector.size),
                 "norm": round(float(np.linalg.norm(vector)), 4), "first_values": vector[:12].tolist()},
                {"index": index, "rows": vector.tolist()})

    def retrieve(self, kind: str) -> tuple[dict, dict]:
        chosen = self.configs[kind]["step"]
        if chosen is None:
            return {"skipped": True, "hits": 0}, {"rows": []}
        ctx = self.context()
        ctx.model_filter = ctx.query.model_filter
        index = ctx.idx.primary_index()
        if kind == "dense":
            vectors = self.read("query_embedding")
            ctx.query_vectors[index] = np.asarray(vectors["rows"], dtype=np.float32)
        step = Step(op=chosen["op"], params={**chosen["params"], "index": index})
        ctx.top_k = step.params.get("top_k") or 10
        hits = online.run_retriever(ctx, step, f"{kind}_retrieval", [])
        return {"hits": len(hits), "method": kind}, {"rows": hits}

    def hits(self, stage: str) -> list[SearchResult]:
        return [SearchResult.model_validate(row) for row in self.read(stage)["rows"]]

    def fusion(self) -> tuple[dict, dict]:
        ctx = self.context()
        config = self.configs["fusion"]
        ctx.top_k = config["top_k"]
        active = {key: self.configs[key]["step"] for key in ("dense", "bm25") if self.configs[key]["step"]}
        if not active:
            raise ValueError("벡터 검색과 BM25 검색 중 하나는 켠 뒤 실행하세요.")
        lists = {key: self.hits(key) for key in active}
        ctx.weights = {key: step["params"].get("weight", 1.0) for key, step in active.items()}
        step = Step.model_validate(config["step"])
        results = online.run_fusion(ctx, step, lists, "result_fusion", []) if len(lists) > 1 else next(iter(lists.values()))[:ctx.top_k]
        return ({"hits": len(results), "method": step.op if len(lists) > 1 else next(iter(lists)),
                 "inputs": {key: len(hits) for key, hits in lists.items()}}, {"rows": results})

    def rerank(self) -> tuple[dict, dict]:
        results, _ = online.run_post(self.context(), self.hits("fusion"), "result_fusion")
        return {"hits": len(results), "skipped": not self.cfg.post}, {"rows": results}

    def assemble_context(self) -> tuple[dict, dict]:
        ctx = self.context()
        hits = self.hits("rerank")
        rows, excluded = online.call_op(ctx, "context", self.cfg.context, (hits,), name="context_assembly",
                                        after=[], input_view={"hits": len(hits)}, key_input=None)
        return {"included": len(rows), "excluded": len(excluded),
                "tokens": sum(row.token_count for row in rows)}, {"rows": rows, "excluded": excluded}

    def records(self) -> list[ContextRecord]:
        return [ContextRecord.model_validate(row) for row in self.read("context")["rows"]]

    def prompt(self) -> tuple[dict, dict]:
        ctx = self.context()
        messages, labels = online.call_op(ctx, "prompt", self.cfg.prompt, (self.work["question"], self.records()),
                                          name="prompt_construction", after=[], input_view=None, key_input=None)
        return {"messages": len(messages), "citations": len(labels)}, {"rows": messages, "labels": labels}

    def generation(self) -> tuple[dict, dict]:
        ctx = self.context()
        messages = self.read("prompt")["rows"]
        result = online.call_op(ctx, "generate", self.cfg.generation, (messages,), name="llm_generation",
                                after=[], input_view={"messages": messages}, key_input=None,
                                output_view=lambda value, _: {k: value[k] for k in ("text", "input_tokens", "output_tokens")})
        return ({"answer": result["text"], "model": self.cfg.generation.params.get("model") or self.cfg.generation.op,
                 "input_tokens": result["input_tokens"], "output_tokens": result["output_tokens"]},
                {"answer": result["text"]})

    def validation(self) -> tuple[dict, dict]:
        ctx = self.context()
        answer = self.read("generation")["answer"]
        report = online._validate(ctx, answer, self.read("prompt")["labels"], self.records())
        sources = render_sources(report)
        return ({"status": report.status, "validation_enabled": bool(self.cfg.validation),
                 "answer": answer + (f"\n\n**출처**\n{sources}" if sources else ""), "notes": report.notes},
                {"rows": report.citations})

    def run(self, stage: str) -> tuple[dict, dict]:
        if stage in ("dense", "bm25"):
            return self.retrieve(stage)
        if stage == "context":
            return self.assemble_context()
        return getattr(self, stage)()
