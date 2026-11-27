"""Citation Validation (규칙 기반).

검사 항목
1. 인용 존재: 답변의 [C#] 라벨이 실제 LLM 에 전달한 근거 목록에 있는가? (없는 라벨 = 환각 인용)
2. 페이지 일치: 답변 본문에 "p.123" / "123페이지" 같은 페이지 표기가 있다면, 인용한 청크의 페이지 중 하나인가?
3. 모델 적용성: 질문 대상 모델이 있다면, 인용한 청크의 적용 모델 목록에 포함되는가?
4. 인용 페이지 확정: 페이지별 경계가 없는 여러 쪽의 근거는 범위로 보존하고 ambiguous_page로 보고한다.
5. 근거 부족 선언: [근거 부족] 마커 또는 "확인할 수 없" 표현 (prompts.ABSTAIN_PHRASES).
쪽 번호는 답변 전체에서 찾으므로 인용 하나가 아니라 보고서 전체의 pages_match 로 남는다.

한계 (중요): 인용이 '존재'한다고 해서 답변 내용이 그 근거로 '뒷받침'된다는 뜻은 아니다.
내용 수준의 Faithfulness 는 별도의 사람 평가 또는 LLM 평가로 판단해야 하며, 여기서는 하지 않는다.
"""
from __future__ import annotations

import re

from app.core.generation.prompts import ABSTAIN_PHRASES
from app.policies.prompt_templates import INSUFFICIENT_MARKER, PARTIAL_ITEM_MARKER
from app.schemas.models import Citation, ContextRecord, ValidationReport

LABEL_RE = re.compile(r"\[(C\d+)\]")
# 페이지 접두어는 독립 표기여야 한다. BP60MA/MFC-P123 같은 제품 식별자의 일부는 제외한다.
# 숫자/접미어 뒤의 한글 조사는 허용한다: "p.57에서", "57페이지의", "57쪽을".
_PAGE_NUMBER = r"(\d{1,3}(?:,\d{3})+|\d{1,4})"
PAGE_RE = re.compile(
    rf"(?<![\w-])(?:p\.?\s*|페이지\s*){_PAGE_NUMBER}(?![A-Za-z0-9_-])"
    rf"|(?<![A-Za-z0-9_-]){_PAGE_NUMBER}\s*(?:페이지|쪽)(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
PAGE_COUNT_BEFORE = re.compile(r"(?:최대|최소|분당|작업당|한\s*(?:장|면)에(?:는)?)\s*$")
PAGE_COUNT_AFTER = re.compile(r"^\s*(?:씩|/\s*분|분량|[이가]\s*(?:하나의|개별|별도)\s*파일)")
APPROXIMATE_QUANTITY = re.compile(r"(?:약|대략|평균)\s*$")
YIELD_DESCRIPTION = re.compile(r"^\s*[은는이가][^.?!\n]{0,100}(?:수명|보장량|인쇄량|출력량)")
PAGE_REFERENCE_AFTER = re.compile(r"^\s*(?:에서|에\s*따르면|에\s*있는|의\s*(?:표|그림|설명)|[을를]?\s*(?:참조|참고))")
SOURCE_WORD = re.compile(r"발췌문|설명서|제공된 (?:자료|근거)|제시된 (?:자료|근거)")
MISSING_END = re.compile(r"(?:확인할 수 없|찾을 수 없|나와 있지 않|안내되어 있지 않|"
                         r"(?:명시|기재|제시|제공)(?:되어 있지 않|되지 않))(?:습니다|았습니다)\.?$")
EXTRA_CLAIM = re.compile(r"[.!?;。！？；].+|(?:지만|이며|이고)[, ]|"
                         r"\d\s*(?:%|매|장|쪽|페이지|개|대|초|분|[kmg]?[bh]z|[kmg]?b\b)", re.IGNORECASE)


def mentioned_page_numbers(answer: str) -> set[int]:
    text = answer.replace("**", "").replace("__", "").replace("`", "")
    numbers: set[int] = set()
    for match in PAGE_RE.finditer(text):
        tail = text[match.end():]
        lead = text[:match.start()]
        if (match[2] and not PAGE_REFERENCE_AFTER.match(tail)
                and (PAGE_COUNT_BEFORE.search(lead) or PAGE_COUNT_AFTER.match(tail)
                     or (APPROXIMATE_QUANTITY.search(lead) and YIELD_DESCRIPTION.match(tail)))):
            continue
        numbers.add(int((match[1] or match[2]).replace(",", "")))
    return numbers


def _only_reports_missing_source(line: str) -> bool:
    text = LABEL_RE.sub("", line).replace("**", "").strip(" -*")
    # A separate unsupported value, instruction, or sentence still needs its own citation.
    return bool(SOURCE_WORD.search(text) and MISSING_END.search(text) and not EXTRA_CLAIM.search(text))


def _declared_insufficient(answer: str, allow_partial_items: bool) -> bool:
    if allow_partial_items and PARTIAL_ITEM_MARKER in answer:
        body, separator, tail = answer.strip().rpartition("\n" + PARTIAL_ITEM_MARKER)
        statements = [line for line in body.splitlines() if line.strip() and not _only_reports_missing_source(line)]
        if (not separator or not tail.strip() or "\n" in tail.strip() or LABEL_RE.search(tail)
                or PARTIAL_ITEM_MARKER in body or INSUFFICIENT_MARKER in answer
                or not statements or not all(LABEL_RE.search(line) and LABEL_RE.sub("", line).strip(" .-*•") for line in statements)):
            return True
        answer = "\n".join(statements)
    return any(phrase in answer for phrase in ABSTAIN_PHRASES)


def validate(answer: str, labels: dict[str, str], context: list[ContextRecord],
             target_models: list[str] | None = None, *, check_pages: bool = True,
             allow_partial_items: bool = False) -> ValidationReport:
    by_id = {c.chunk_id: c for c in context}
    cited_labels = list(dict.fromkeys(LABEL_RE.findall(answer)))
    mentioned_pages = mentioned_page_numbers(answer)
    citations: list[Citation] = []
    notes: list[str] = []

    for lab in cited_labels:
        cid = labels.get(lab)
        ctx = by_id.get(cid) if cid else None
        if ctx is None:
            citations.append(Citation(chunk_id=cid or lab, exists_in_context=False,
                                      notes=[f"라벨 {lab} 은 전달된 근거에 없음"]))
            continue
        pages = list(dict.fromkeys(ctx.pdf_pages))
        exact = len(pages) == 1
        cit = Citation(chunk_id=cid, source_file=ctx.source_file,
                       pdf_page=pages[0] if exact else None,
                       printed_page=ctx.printed_pages[0] if exact and ctx.printed_pages else None,
                       exists_in_context=True)
        if not exact:
            cit.pdf_pages = pages
            cit.printed_pages = list(ctx.printed_pages)
            cit.notes.append("페이지별 본문 경계가 확인되지 않아 정확한 인용 쪽을 확정할 수 없음")
        if target_models:
            if not ctx.applicable_models:
                cit.model_applicable = None
                cit.notes.append("근거의 적용 모델 불명확")
            else:
                cit.model_applicable = any(m in ctx.applicable_models for m in target_models)
        citations.append(cit)

    # 페이지 표기 검사: 인용한 근거의 인쇄 페이지·PDF 페이지 중 어느 것과도 맞지 않으면 불일치
    pages_match = None
    if check_pages and mentioned_pages:
        valid_pages = set()
        for c in citations:
            ctx = by_id.get(c.chunk_id)
            if ctx:
                valid_pages |= set(ctx.pdf_pages) | {int(p) for p in ctx.printed_pages if p.isdigit()}
        bad = sorted(mentioned_pages - valid_pages)
        pages_match = not bad
        if bad:
            notes.append(f"답변에 언급된 페이지 {bad} 가 인용 근거의 페이지와 일치하지 않음")

    declared = _declared_insufficient(answer, allow_partial_items)
    rep = ValidationReport(citations=citations, has_citations=bool(citations),
                           all_citations_exist=bool(citations) and all(c.exists_in_context for c in citations),
                           declared_insufficient=declared, pages_match=pages_match, notes=notes)
    flags = [c.model_applicable for c in citations if c.model_applicable is not None]
    rep.all_models_applicable = all(flags) if flags else None

    if citations and not rep.all_citations_exist:
        rep.status = "invalid_citation"
    elif pages_match is False:
        rep.status = "page_mismatch"
    elif rep.all_models_applicable is False:
        rep.status = "model_mismatch"
    elif declared:
        rep.status = "insufficient_evidence"
    elif any(c.exists_in_context and c.pdf_page is None for c in citations):
        rep.status = "ambiguous_page"
        rep.notes.append("여러 쪽의 청크를 첫 쪽으로 간주하지 않음. 페이지별 근거로 다시 생성해야 함")
    elif not citations:
        rep.status = "no_citation"
    else:
        rep.status = "valid"
    return rep


def render_sources(report: ValidationReport) -> str:
    """최종 답변 하단 출처 목록 (메타데이터에서 생성 — LLM 이 만든 것이 아님)."""
    lines = []
    for c in report.citations:
        if c.exists_in_context:
            if c.pdf_page is not None:
                lines.append(f"- {c.source_file} · PDF {c.pdf_page}쪽 (인쇄 페이지 {c.printed_page}) · {c.chunk_id}")
            else:
                pages = ", ".join(map(str, c.pdf_pages)) or "불명확"
                printed = ", ".join(c.printed_pages) or "불명확"
                lines.append(f"- {c.source_file} · PDF {pages}쪽 (인용 쪽 미확정; 인쇄 페이지 {printed}) · {c.chunk_id}")
    return "\n".join(lines)


def answer_with_sources(answer: str, report: ValidationReport) -> str:
    """사용자에게 보여 줄 최종 답변: LLM 답변 + 시스템이 붙인 출처 목록."""
    sources = render_sources(report)
    return answer + (f"\n\n**출처**\n{sources}" if sources else "")
