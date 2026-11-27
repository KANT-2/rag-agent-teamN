"""Personal execution credentials; submission/grading credentials have a separate policy."""
from __future__ import annotations

from app import operators
from app.config import PipelineConfig, Step


def requires_openai(cfg: PipelineConfig, generate: bool, *, prebuilt: bool = False) -> bool:
    """Include index construction and dense warmup, even for generation-only run modes.

    Provider-scoped operators currently use the OpenAI credential boundary. A restored
    vector asset skips corpus embedding/representation, but query embedding still runs.
    Cache hits never authorize a later miss to use the server's or grading key.
    """
    steps: list[tuple[str, Step]] = [("query", step) for step in cfg.query]
    if not prebuilt:
        steps.append(("parse", cfg.parse))
        if cfg.chunking.stream:
            steps.append(("stream", cfg.chunking.stream))
        steps.extend(("chunk", step) for level in cfg.chunking.levels for step in level.steps)
        for index in cfg.indexes:
            steps.append(("represent", index.represent))
            if index.embedder:
                steps.append(("embed", index.embedder))
    # The runner warms up every configured dense retriever before evaluating questions.
    for stage in cfg.retrieval:
        for retriever in stage.retrievers:
            if operators.get("retrieve", retriever.op).needs_embedding:
                embedder = cfg.index(retriever.params["index"]).embedder
                if embedder:
                    steps.append(("embed", embedder))
            if cfg.mode == "rag" or not generate:
                steps.append(("retrieve", retriever))
        if stage.fuse and (cfg.mode == "rag" or not generate):
            steps.append(("fuse", stage.fuse))
    if cfg.mode == "rag" or not generate:
        steps.extend(("post", step) for step in cfg.post)
    if cfg.mode != "llm_only":
        steps.append(("context", cfg.context))
    if generate:
        steps.extend((("prompt", cfg.prompt), ("generate", cfg.generation)))
        steps.extend(("validate", step) for step in cfg.validation)
    return any((op := operators.get(slot, step.op)).is_provider_scoped(op.parse(step.params))
               for slot, step in steps)


def require_personal_key(cfg: PipelineConfig, generate: bool, key: str | None, *, prebuilt: bool = False) -> None:
    if not key and requires_openai(cfg, generate, prebuilt=prebuilt):
        raise ValueError("이 실행에는 본인의 OpenAI API 키가 필요합니다. 설정에서 개인 키를 연결하거나 요청에 직접 전달하세요.")
