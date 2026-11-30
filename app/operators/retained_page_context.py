"""Spend the remaining context budget on source pages containing selected passages."""
from __future__ import annotations

from collections import defaultdict

from app.core.chunking.chunkers import approx_token_count
from app.core.generation.context import context_provenance
from app.operators import operator
from app.operators.answer_ops import BudgetParams, budget
from app.schemas.models import ContextRecord, ExcludedChunk


def _retains(parent, child, record):
    if (len(parent.pdf_pages) != 1 or parent.pdf_pages != record.pdf_pages
            or parent.document_id != child.document_id or parent.source_file != record.source_file or parent.printed_pages != record.printed_pages
            or parent.model_scope_basis != record.model_scope_basis
            or set(parent.applicable_models) != set(record.applicable_models)
            or set(parent.conditions) != set(child.conditions) or parent.table != record.table
            or record.char_start is None or record.char_end is None):
        return False
    left = record.char_start - parent.char_start
    right = record.char_end - parent.char_start
    return 0 <= left < right <= len(parent.text) and parent.text[left:right].strip() == record.text


@operator("context", "retained_pages", "선택 근거를 보존하는 페이지 확장", BudgetParams,
          "선택된 청크의 원문과 모델 범위를 보존하고 남은 토큰 안에 들어오는 같은 쪽 부모만 전달합니다.")
def retained_pages(hits, p: BudgetParams, ctx):
    records, excluded = budget(hits, p, ctx)
    groups = defaultdict(list)
    for position, record in enumerate(records):
        child = ctx.idx.by_id.get(record.chunk_id)
        if child and child.parent_id:
            groups[child.parent_id].append((position, child, record))

    used = sum(record.token_count for record in records)
    replacements = {}
    covered = []
    removed = set()
    present = {record.chunk_id for record in records}
    for parent_id, members in groups.items():
        parent = ctx.idx.by_id.get(parent_id)
        if parent is None or parent_id in present or not all(_retains(parent, child, record) for _, child, record in members):
            continue
        if len(members) == 1 and parent.text == members[0][2].text:
            continue
        tokens = approx_token_count(parent.passage)
        new_used = used + tokens - sum(record.token_count for _, _, record in members)
        if new_used > p.max_tokens:
            continue
        children = [record.chunk_id for _, _, record in members]
        first = members[0][0]
        replacements[first] = ContextRecord(
            **{**context_provenance(parent), "expanded_from": children},
            chunk_id=parent.chunk_id, pdf_pages=parent.pdf_pages, text=parent.text, table=parent.table,
            token_count=tokens, char_start=parent.char_start, char_end=parent.char_end,
        )
        covered.extend(ExcludedChunk(chunk_id=cid, reason=f"retained_in_page:{parent_id}") for cid in children)
        removed.update(position for position, _, _ in members[1:])
        used = new_used
    result = [replacements.get(i, record) for i, record in enumerate(records) if i not in removed]
    if p.order == "document" and replacements:
        result.sort(key=lambda record: (record.source_file, record.char_start or 0))
    included_ids = {record.chunk_id for record in result}
    return result, [e for e in excluded + covered if e.chunk_id not in included_ids]
