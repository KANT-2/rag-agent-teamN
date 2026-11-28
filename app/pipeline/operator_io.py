"""Cache representations and trace output for online pipeline operators."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.config import Step
from app.observability.tracer import SNIPPET_CHARS
from app.schemas.models import SearchResult


def _same(v: Any) -> Any:
    return v


@dataclass(frozen=True)
class SlotIO:
    """칸마다 연산자 결과를 캐시에 넣고 빼는 방법(encode/decode)과 Trace 에 보여 주는 방법.
    output(결과, 메모, 캐시 적중) → Trace 출력(view), summary(결과, view, 입력 인자) → Trace 요약."""
    encode: Callable[[Any], Any] = _same
    decode: Callable[[Any], Any] = _same
    output: Callable[[Any, dict, bool], Any] = lambda v, note, hit: v
    summary: Callable[[Any, Any, tuple], dict] = lambda v, view, args: {}


def dump_hits(hits: list[SearchResult]) -> list[dict]:
    return [hit.model_dump() for hit in hits]


def _load_hits(rows: list[dict]) -> list[SearchResult]:
    return [SearchResult.model_validate(row) for row in rows]


def _hit_preview(hit: SearchResult) -> dict:
    """Trace에 표시할 순위, 출처와 본문 앞부분."""
    text = hit.text[:SNIPPET_CHARS]
    return {
        "rank": hit.rank,
        "chunk_id": hit.chunk_id,
        "score": round(hit.score, 5),
        "method": hit.retrieval_method,
        "source_file": hit.source_file,
        "pdf_pages": hit.pdf_pages,
        "section": hit.section_title,
        "models": hit.applicable_models,
        "vector_row": hit.vector_row,
        "level": hit.level,
        "index": hit.index,
        "parent_id": hit.parent_id,
        "expanded_from": hit.expanded_from,
        "details": hit.details,
        "text": text + ("…" if len(hit.text) > SNIPPET_CHARS else ""),
    }


def _hits_view(hits: list[SearchResult], note: dict, cached: bool) -> dict:
    return {**note, "results": [_hit_preview(hit) for hit in hits]}


def _from_multiple_retrievers(hit: SearchResult) -> bool:
    return sum(bool(rank) for rank in hit.details.get("ranks", {}).values()) > 1


def generation_view(resp: dict, cached: bool) -> dict:
    """화면·Trace 용 답변 생성 결과. 캐시에서 온 응답은 이번 실행의 시간·비용을 0 으로 본다."""
    return {"answer": resp["text"], "input_tokens": resp["input_tokens"], "output_tokens": resp["output_tokens"],
            "cost_usd": 0.0 if cached and resp["cost_usd"] is not None else resp["cost_usd"],
            "latency_ms": 0.0 if cached else round(resp["latency_ms"], 1), "cached": cached,
            "notes": list(resp.get("notes") or [])
            + ([f"캐시된 응답 (처음 생성 {resp['latency_ms']:.0f} ms)"] if cached else []),
            # 메시지는 입력에 있으므로 빼고 모델·파라미터만
            "request": {k: v for k, v in (resp["request"] or {}).items() if k != "messages"}}


def _post_summary(hits: list[SearchResult], view: dict, args: tuple) -> dict:
    return {
        "n_in": len(args[0]),
        "n": len(hits),
        "moved": sum(1 for change in view.get("rank_changes", []) if change["rank_change"]),
        "excluded": len(view.get("excluded", [])),
        "expanded": sum(1 for hit in hits if hit.expanded_from),
    }


def _context_view(context: tuple, note: dict, cached: bool) -> dict:
    included, excluded = context
    return {"included": [record.model_dump() for record in included],
            "excluded": [record.model_dump() for record in excluded]}


def _context_summary(context: tuple, view: dict, args: tuple) -> dict:
    included, excluded = context
    return {"included": len(included), "excluded": len(excluded),
            "tokens": sum(record.token_count for record in included)}


SLOT_IO: dict[str, SlotIO] = {
    "retrieve": SlotIO(dump_hits, _load_hits, _hits_view,
                       lambda hits, view, args: {"n": len(hits), "top_score": hits[0].score if hits else None}),
    "fuse": SlotIO(dump_hits, _load_hits, _hits_view,
                   lambda hits, view, args: {"n": len(hits), "both": sum(_from_multiple_retrievers(h) for h in hits)}),
    "post": SlotIO(dump_hits, _load_hits, _hits_view, _post_summary),
    "context": SlotIO(output=_context_view, summary=_context_summary),
    "prompt": SlotIO(output=lambda value, note, cached: {"messages": value[0], "labels": value[1]}),
    "generate": SlotIO(output=lambda response, note, cached: generation_view(response, cached),
                       summary=lambda value, view, args: {key: view[key] for key in
                                                          ("input_tokens", "output_tokens", "latency_ms", "cost_usd")}),
}


def post_audit(before: list[SearchResult], after: list[SearchResult], step: Step) -> dict:
    """Report rank changes and exclusions against this stage's input."""
    old = {h.chunk_id: h for h in before}
    represented = {cid for h in after for cid in [h.chunk_id, *h.expanded_from]}
    changes = [{"chunk_id": h.chunk_id, "from_rank": old[h.chunk_id].rank, "to_rank": h.rank,
                "rank_change": old[h.chunk_id].rank - h.rank} for h in after if h.chunk_id in old]
    if step.op == "min_score":
        reason = f"below_min_score({step.params.get('min_score', 0)})"
    elif step.op == "rerank_rrf":
        reason = f"beyond_rerank_rrf_top_k({len(after)})"
    elif step.op in {"mmr", "rerank", "limit"}:
        reason = f"beyond_{step.op}_top_k({step.params.get('top_k')})"
    else:
        reason = f"removed_by:{step.op}"
    return {"rank_changes": changes,
            "excluded": [{"chunk_id": h.chunk_id, "rank": h.rank, "score": h.score, "reason": reason}
                         for h in before if h.chunk_id not in represented]}


def fusion_exclusions(lists: dict[str, list[SearchResult]], hits: list[SearchResult], top_k: int) -> list[dict]:
    kept = {hit.chunk_id for hit in hits}
    missing = dict.fromkeys(hit.chunk_id for results in lists.values() for hit in results if hit.chunk_id not in kept)
    return [{"chunk_id": chunk_id, "reason": f"beyond_fusion_top_k({top_k})"} for chunk_id in missing]
