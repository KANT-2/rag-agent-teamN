"""단계별 RAG 작업: 작업에 저장된 앞 단계 결과를 읽어 한 단계만 실행한다.

단계 정의(이름·앞 단계)는 app/pipeline/stages.py, 실제 연산은 offline·online 파이프라인과 같은 함수를 쓴다.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np

from app import operators
from app.config import PipelineConfig, Step
from app.core.validation.citations import answer_with_sources
from app.observability.tracer import Tracer
from app.pipeline import online, stages
from app.pipeline.chunk_levels import level_stats
from app.pipeline.index_store import load_index
from app.pipeline.offline import (
    PreparedChunks,
    build_index,
    chunk_document,
    dataset_version,
    list_pdfs,
    parse_pdf_cached,
    parse_summary,
    write_parsed,
)
from app.schemas.models import (
    Chunk,
    ContextRecord,
    Document,
    DocumentPage,
    SearchQuery,
    SearchResult,
)


def pipeline_config(base: PipelineConfig, configs: dict) -> PipelineConfig:
    """작업의 단계 설정 → 파이프라인 설정. 검색기·합치기(dense·bm25·fusion)는 단계마다 따로 실행하므로 넣지 않는다."""
    data = stages.single_index_config(base, parse=configs["parse"], chunking=configs["chunking"],
                                      embedder=configs["embed"])
    online_settings = {key: configs[key] for key in stages.ONLINE if key not in stages.RETRIEVAL}
    return PipelineConfig.model_validate(stages.apply(data, online_settings))


def work_source_files(work: dict) -> list[str]:
    return work["state"].get("source_files") or [work["source_file"]]


def source_pdfs(work: dict) -> list[Path]:
    filenames = work_source_files(work)
    available = {path.name: path for path in list_pdfs()}
    pdfs = [available[name] for name in filenames if name in available]
    if len(pdfs) != len(filenames) or dataset_version(pdfs) != work["source_version"]:
        raise ValueError("원본 PDF가 바뀌었습니다. 새 작업에서 다시 시작하세요.")
    return pdfs


def source_pdf(work: dict, filename: str | None = None) -> Path:
    pdfs = source_pdfs(work)
    if filename is None:
        return pdfs[0]
    for pdf in pdfs:
        if pdf.name == filename:
            return pdf
    raise KeyError("작업에 포함된 PDF를 찾을 수 없습니다.")


def output_documents(payload: dict) -> list[dict]:
    return payload.get("documents") or [payload["document"]]


class StepExecution:
    """작업 하나의 한 단계 실행. read(stage) 는 그 단계의 저장된 결과(payload)를 돌려준다."""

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
        pdfs = source_pdfs(self.work)
        documents, rows, summaries = [], [], {}
        for i, pdf in enumerate(pdfs):
            self.progress(f"{pdf.name}의 본문과 표를 추출하는 중", i, len(pdfs))
            with self.tracer.stage("pdf_parsing", input={"file": pdf.name}, config=self.cfg.parse) as trace:
                document, pages = parse_pdf_cached(pdf, self.cfg, trace)
                self.progress(f"{pdf.name}의 추출 결과 {len(pages)}쪽을 저장하는 중", i, len(pdfs))
                artifact = write_parsed(pdf, document, pages, self.cfg.parse, self.attempt_id, self.work["work_id"])
                trace.artifacts.append(artifact)
                trace.summary = parse_summary(document, pages)
                trace.output = {"artifact": artifact}
            documents.append(document.model_dump())
            rows.extend(pages)
            summaries[pdf.name] = {**trace.summary, "artifact": artifact}
        if len(documents) == 1:
            return next(iter(summaries.values())), {"document": documents[0], "rows": rows}
        return {"pages": len(rows), "documents": summaries}, {"documents": documents, "rows": rows}

    def chunking(self) -> tuple[dict, dict]:
        result = self.read("parse")
        documents, units = [], []
        by_file = {}
        for row in result["rows"]:
            by_file.setdefault(row["source_file"], []).append(DocumentPage.model_validate(row))
        for source in output_documents(result):
            document = Document.model_validate(source)
            stream, chunks = chunk_document(document, by_file.get(document.source_file, []), self.cfg)
            units.extend(chunks)
            documents.append({"document_id": document.document_id, "source_file": document.source_file,
                              "text": stream.text, "page_starts": stream.page_starts})
        summary = {"chunks": len(units), "levels": level_stats(units),
                   "documents": [doc["source_file"] for doc in documents]}
        return summary, {"rows": units, "documents": documents}

    def embed(self) -> tuple[dict, dict]:
        pdfs = source_pdfs(self.work)
        data = self.read("chunking")
        output_id = self.work["state"]["outputs"]["chunking"]
        prepared = PreparedChunks(output_id, self.work["source_version"],
                                  [Chunk.model_validate(row) for row in data["rows"]],
                                  [{key: doc[key] for key in ("document_id", "source_file", "text")}
                                   for doc in output_documents(data)])
        indexed = {unit.source_file for unit in prepared.units if unit.level == self.cfg.indexes[-1].level}
        missing = [pdf.name for pdf in pdfs if pdf.name not in indexed]
        if missing:
            raise ValueError(f"색인에 쓸 청크가 없는 PDF가 있습니다. {', '.join(missing)}의 청킹 설정을 확인하세요.")
        index = build_index(self.cfg, self.work["owner"], pdfs, progress=lambda message: self.progress(message, None, None),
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
        step, text = ctx.query_embedding_input(index)
        vector = ctx.query_vector(index)
        return ({"model": step.params.get("model") or step.op, "input_text": text, "dimension": int(vector.size),
                 "norm": round(float(np.linalg.norm(vector)), 4), "first_values": vector[:12].tolist()},
                {"index": index, "rows": vector.tolist()})

    def retrieve(self, kind: str) -> tuple[dict, dict]:
        chosen = self.configs[kind]["step"]
        if chosen is None:
            return {"skipped": True, "hits": 0}, {"rows": []}
        ctx = self.context()
        ctx.model_filter = ctx.query.model_filter
        index = ctx.idx.primary_index()
        needs_embedding = operators.get("retrieve", chosen["op"]).needs_embedding
        if needs_embedding:
            vectors = self.read("query_embedding")
            ctx.set_query_vector(index, np.asarray(vectors["rows"], dtype=np.float32))
        step = Step(op=chosen["op"], params={**chosen["params"], "index": index})
        ctx.top_k = step.params.get("top_k") or online.DEFAULT_TOP_K
        after = ["query_embedding" if needs_embedding else "query_processing"]
        hits = online.run_retriever(ctx, step, _trace_name("retrieve", step.op), after)
        return {"hits": len(hits), "method": kind, "query_tokens": ctx.note.get("query_tokens")}, {"rows": hits}

    def hits(self, stage: str) -> list[SearchResult]:
        return [SearchResult.model_validate(row) for row in self.read(stage)["rows"]]

    def fusion(self) -> tuple[dict, dict]:
        config = self.configs["fusion"]
        active = {key: self.configs[key]["step"] for key in ("dense", "bm25") if self.configs[key]["step"]}
        if not active:
            raise ValueError("벡터 검색과 BM25 검색 중 하나는 켠 뒤 실행하세요.")
        ctx = self.context()
        ctx.top_k = config["top_k"]
        lists = {key: self.hits(key) for key in active}
        ctx.weights = {key: step["params"].get("weight", 1.0) for key, step in active.items()}
        step = Step.model_validate(config["step"])
        name = _trace_name("fuse", step.op)
        after = [_trace_name("retrieve", item["op"]) for item in active.values()]
        if len(lists) > 1:
            results = online.run_fusion(ctx, step, lists, name, after)
        else:
            results = next(iter(lists.values()))[:ctx.top_k]
            with self.tracer.stage(name, after=after, config={"top_k": ctx.top_k}) as trace:
                trace.summary = {"method": next(iter(lists)), "n": len(results)}
                trace.output = {"results": [result.model_dump() for result in results]}
        return ({"hits": len(results), "method": step.op if len(lists) > 1 else next(iter(lists)),
                 "inputs": {key: len(hits) for key, hits in lists.items()}}, {"rows": results})

    def rerank(self) -> tuple[dict, dict]:
        fusion = Step.model_validate(self.configs["fusion"]["step"])
        results, _ = online.run_post(self.context(), self.hits("fusion"), _trace_name("fuse", fusion.op))
        return {"hits": len(results), "skipped": not self.cfg.post}, {"rows": results}

    def assemble_context(self) -> tuple[dict, dict]:
        ctx = self.context()
        hits = self.hits("rerank")
        rows, excluded = online.call_op(
            ctx, "context", self.cfg.context, (hits,), name="context_assembly", after=None,
            input_view={"n_results": len(hits), "results": [hit.chunk_id for hit in hits]}, key_input=None,
            output_view=lambda value, _: {"included": value[0], "excluded": value[1]},
        )
        return {"included": len(rows), "excluded": len(excluded),
                "tokens": sum(row.token_count for row in rows)}, {"rows": rows, "excluded": excluded}

    def records(self) -> list[ContextRecord]:
        return [ContextRecord.model_validate(row) for row in self.read("context")["rows"]]

    def prompt(self) -> tuple[dict, dict]:
        ctx = self.context()
        question = self.work["question"]
        messages, labels = online.call_op(
            ctx, "prompt", self.cfg.prompt, (question, self.records()), name="prompt_construction",
            after=["context_assembly"], input_view={"question": question}, key_input=None,
            output_view=lambda value, _: {"messages": value[0], "labels": value[1]},
        )
        return {"messages": len(messages), "citations": len(labels)}, {"rows": messages, "labels": labels}

    def generation(self) -> tuple[dict, dict]:
        ctx = self.context()
        messages = self.read("prompt")["rows"]
        result = online.call_op(
            ctx, "generate", self.cfg.generation, (messages,), name="llm_generation",
            after=["prompt_construction"], input_view={"messages": messages}, key_input=None,
            output_view=lambda value, _: {"answer": value["text"], "input_tokens": value["input_tokens"],
                                          "output_tokens": value["output_tokens"], "notes": value.get("notes", [])},
        )
        return ({"answer": result["text"], "model": self.cfg.generation.params.get("model") or self.cfg.generation.op,
                 "input_tokens": result["input_tokens"], "output_tokens": result["output_tokens"],
                 "notes": result.get("notes", [])},
                {"answer": result["text"]})

    def validation(self) -> tuple[dict, dict]:
        ctx = self.context()
        answer = self.read("generation")["answer"]
        report = online.validate_answer(ctx, answer, self.read("prompt")["labels"], self.records())
        if not self.cfg.validation:
            with self.tracer.stage("citation_validation", after=["llm_generation"]) as trace:
                trace.output = report.model_dump()
                trace.summary = {"validation_enabled": False, "status": report.status}
        return ({"status": report.status, "validation_enabled": bool(self.cfg.validation),
                 "answer": answer_with_sources(answer, report), "notes": report.notes},
                {"rows": report.citations})

    def run(self, stage: str) -> tuple[dict, dict]:
        """(요약, 저장할 결과). 단계 key 마다 실행 함수가 하나씩 있다."""
        runners: dict[str, Callable[[], tuple[dict, dict]]] = {
            "parse": self.parse, "chunking": self.chunking, "embed": self.embed, "query": self.query,
            "query_embedding": self.query_embedding, "dense": lambda: self.retrieve("dense"),
            "bm25": lambda: self.retrieve("bm25"), "fusion": self.fusion, "rerank": self.rerank,
            "context": self.assemble_context, "prompt": self.prompt, "generation": self.generation,
            "validation": self.validation,
        }
        assert set(runners) == set(stages.BY_KEY), "stages.WORKFLOW 와 실행 함수가 어긋났습니다"
        return runners[stage]()


def _trace_name(slot: str, op: str) -> str:
    return operators.get(slot, op).trace_name or op
