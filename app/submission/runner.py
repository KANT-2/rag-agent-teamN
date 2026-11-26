"""Execute the selected submission for a fresh question and translate Runner evidence."""
from __future__ import annotations

from app.cancellation import checkpoint, deadline_scope
from app.config import PipelineConfig
from app.core.validation.citations import LABEL_RE
from app.observability.provider_usage import (
    ProviderUsage,
    UsageUnavailable,
    collect_usage,
)
from app.pipeline.online import run_query
from app.submission import grading_key, selection

MAX_EVIDENCE = 5
MAX_RETRIEVED_IDS = 20
MAX_ANSWER_LENGTH = 4000
MAX_JSON_BYTES = 64 * 1024
RUNNER_TIMEOUT_SECONDS = 50.0
ABSTAIN_ANSWER = "제공된 설명서에서 해당 정보를 찾을 수 없습니다."


class RunnerUnavailable(RuntimeError):
    pass


def _evidence(result: dict) -> list[dict]:
    contexts = {item["chunk_id"]: item for item in result.get("context", [])}
    pages = {item.document_id: item.pages for item in selection.OFFICIAL_DOCUMENTS}
    output = []
    used = set()
    for citation in result.get("validation", {}).get("citations", []):
        if not citation.get("exists_in_context") or citation.get("model_applicable") is False:
            continue
        ctx = contexts.get(citation["chunk_id"])
        if not ctx or ctx["source_file"] != citation.get("source_file"):
            continue
        document_id = selection.official_document_id(ctx["source_file"])
        page = citation.get("pdf_page")
        if (document_id is None or type(page) is not int or not 1 <= page <= pages[document_id]
                or page not in ctx["pdf_pages"] or (document_id, page) in used):
            continue
        used.add((document_id, page))
        entry = {"document_id": document_id, "pdf_page": page}
        if ctx.get("section_title"):
            entry["section"] = ctx["section_title"][:200]
        output.append(entry)
        if len(output) == MAX_EVIDENCE:
            break
    return output


def _response(result: dict, usage: ProviderUsage, model: str, embedding_model: str) -> dict:
    generation = result["generation"]
    from_cache = generation.get("cached") is True
    if not usage.generation_calls and not from_cache:
        raise UsageUnavailable("실제 생성 토큰 사용량을 확인할 수 없습니다.")
    answer = LABEL_RE.sub("", generation["answer"]).strip()[:MAX_ANSWER_LENGTH]
    evidence = _evidence(result)
    validation = result.get("validation", {})
    abstained = (not answer or not evidence or validation.get("declared_insufficient") is True
                 or validation.get("status") in ("invalid_citation", "page_mismatch", "model_mismatch", "ambiguous_page"))
    ids = list(dict.fromkeys(hit["chunk_id"] for hit in result.get("retrieval", [])))
    return {
        "answer": ABSTAIN_ANSWER if abstained else answer,
        "evidence": [] if abstained else evidence,
        "abstained": abstained,
        "retrieved_chunk_ids": ids[:MAX_RETRIEVED_IDS],
        "usage": {
            "model": model,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "total_tokens": usage.input_tokens + usage.output_tokens,
            "embedding_model": embedding_model,
            "cache_hit": from_cache and not usage.generation_calls and not usage.embedding_calls,
        },
    }


def invoke(question: str, deadline: float, deployed_commit: str | None) -> dict:
    """deployed_commit: 실행 중인 코드의 커밋 (모르면 None → 활성 제출과 맞출 수 없어 실행하지 않는다)."""
    with deadline_scope(deadline):
        checkpoint()
        active = selection.active_submission()
        if active is None:
            raise RunnerUnavailable("활성 제출 버전이 없습니다.")
        if deployed_commit is None or deployed_commit != active["commit_sha"]:
            raise RunnerUnavailable("실행 코드와 활성 제출 버전의 커밋이 일치하지 않습니다.")
        key = grading_key.grading_openai_key()
        if not key:
            raise RunnerUnavailable("채점용 OpenAI API 키가 설정되지 않았습니다.")
        checkpoint()
        config = PipelineConfig.model_validate(active["config"])
        model = config.generation.params["model"]
        embedding_model = next(index.embedder.params["model"] for index in config.indexes if index.embedder)
        with collect_usage(model, embedding_model) as usage:
            result = run_query(question, config, active["index_version"], "submission:" + active["submission_id"],
                               openai_api_key=key, propagate_errors=True, shared_submission=True)
        checkpoint()
        return _response(result, usage, model, embedding_model)
