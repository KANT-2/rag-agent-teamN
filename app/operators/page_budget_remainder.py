"""Fill unused space after the standard context builder has selected its full pages."""
from pydantic import Field

from app.core.chunking.chunkers import approx_token_count
from app.operators import operator
from app.operators.answer_ops import BudgetParams, budget
from app.operators.capped_page_paragraphs import _excerpt
from app.schemas.models import ExcludedChunk


class RemainderParams(BudgetParams):
    min_excerpt_tokens: int = Field(32, ge=1, le=2048, title="추가 발췌의 최소 토큰")


@operator("context", "page_budget_remainder", "남은 예산에 같은 쪽 문단 보충", RemainderParams,
          "원래 선택한 문맥을 보존하고, 토큰 한도로 빠진 페이지에서 남은 공간에 맞는 연속 문단을 보충합니다.")
def page_budget_remainder(hits, p: RemainderParams, ctx):
    records, excluded = budget(hits, p, ctx)
    remaining = p.max_tokens - sum(r.token_count for r in records)
    over_budget = {r.chunk_id for r in excluded if r.reason.startswith("token_budget(")}
    selected = {r.source_chunk_id for r in records}
    additions = {}
    for hit in hits:
        if len(records) >= p.top_k or remaining < p.min_excerpt_tokens:
            break
        if hit.chunk_id not in over_budget or hit.chunk_id in selected or len(hit.pdf_pages) != 1:
            continue
        if approx_token_count(hit.passage) <= remaining:
            # A later superset replacement during the first pass can release space.
            whole, _ = budget([hit], p, ctx)
            record = whole[0]
        else:
            record = _excerpt(hit, ctx.idx, remaining)
            if record is None or record.token_count < p.min_excerpt_tokens:
                continue
        if p.dedupe and any(r.source_file == record.source_file and r.pdf_pages == record.pdf_pages
                            and r.applicable_models == record.applicable_models and r.model_scope_basis == record.model_scope_basis
                            and r.section_title == record.section_title and r.table == record.table
                            and record.text in r.text for r in records):
            continue
        records.append(record)
        selected.add(hit.chunk_id)
        additions[hit.chunk_id] = record.chunk_id
        remaining -= record.token_count

    if additions:
        excluded = [r for r in excluded if r.chunk_id not in additions]
        excluded.extend(ExcludedChunk(chunk_id=cid, reason=f"partial_excerpt:{eid}")
                        for cid, eid in additions.items() if cid != eid)
        if p.order == "document":
            records.sort(key=lambda r: (r.source_file, r.char_start or 0))
    return records, excluded
