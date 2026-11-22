"""검색된 조각으로 답변을 만든다 (발제문 STEP 4). 재정렬(C)도 여기서 같은 LLM 으로 한다."""

from .config import ABSTAIN_ANSWER, TARGET_MODELS
from .ingest.chunker import DOC_LABELS
from .llm import chat_json

SYSTEM_PROMPT = f"""당신은 Brother 프린터·복합기 기술지원 상담원입니다. 아래 [근거]에 적힌 내용만 사용해 한국어로 답합니다.

규칙
1. 질문에 나온 모델을 기준으로 답합니다. 각 근거의 "적용 모델"에 그 모델이 들어 있는 근거만 씁니다.
2. 표·목록 안의 괄호 모델 목록, 예: "• (HL-L2464DW/DCP-L2605DW)" 는 바로 뒤의 값이 그 모델들에만 해당한다는 뜻입니다. 질문 모델이 들어 있는 괄호의 값만 쓰고, 다른 모델의 값과 섞지 않습니다.
3. 근거에 답이 있으면 반드시 답합니다. 일부만 있으면 확인되는 부분까지 답합니다.
4. 다음 경우에만 거부합니다: 근거가 질문과 관계없을 때, 또는 설명서에 없는 정보(가격, 출시일, 구매처, 보증 기간, 다른 회사 제품 등)를 물을 때. 거부할 때는 abstained=true, answer="{ABSTAIN_ANSWER}", evidence=[] 로 씁니다.
5. 두 모델 이상을 묻는 질문은 모델별로 나눠 답합니다. 어떤 기능의 근거가 한 모델의 적용 모델에만 있으면, 그 기능은 그 모델에 해당한다고 분명히 씁니다.
6. 절차는 번호를 붙여 핵심 단계를 순서대로, 수치는 단위까지 원문 그대로 씁니다. 모델명을 답에 밝힙니다.
7. 근거에 없는 내용을 추측하거나 지어내지 않습니다.
8. evidence 에는 답의 근거가 된 [근거 번호]를 중요한 순서로 최대 5개 넣습니다."""

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "abstained": {"type": "boolean"},
        "evidence": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["answer", "abstained", "evidence"],
    "additionalProperties": False,
}

RERANK_SCHEMA = {
    "type": "object",
    "properties": {"ranking": {"type": "array", "items": {"type": "integer"}}},
    "required": ["ranking"],
    "additionalProperties": False,
}


def _models_line(models: list[str]) -> str:
    if not models:
        return "질문에 모델명이 없음 (두 설명서 전체에서 찾음)"
    return ", ".join(f"{m} ({DOC_LABELS[TARGET_MODELS[m]]})" for m in models)


def format_chunk(n: int, c: dict, max_chars: int | None = None) -> str:
    text = c["text"] if max_chars is None else c["text"][:max_chars]
    place = c["section"] + (f" > {c['subheading']}" if c.get("subheading") and c["subheading"] != c["title"] else "")
    scope = "" if c["model_restricted"] else " (설명서 공통)"
    return (
        f"[근거 {n}] {DOC_LABELS[c['document_id']]} PDF {c['pdf_page']}쪽 | {place}\n"
        f"적용 모델: {', '.join(c['applicable_models'])}{scope}\n{text}"
    )


def generate(question: str, models: list[str], chunks: list[dict]) -> tuple[dict, dict]:
    context = "\n\n".join(format_chunk(i + 1, c) for i, c in enumerate(chunks))
    user = f"[질문] {question}\n[질문의 대상 모델] {_models_line(models)}\n\n{context}"
    out, usage = chat_json(
        [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
        ANSWER_SCHEMA,
    )
    return out, usage


def rerank(question: str, models: list[str], chunks: list[dict], top: int) -> tuple[list[int], dict]:
    """후보 조각들을 질문과의 관련도 순으로 다시 정렬한 번호(0부터) 목록을 돌려준다."""
    context = "\n\n".join(format_chunk(i + 1, c, max_chars=450) for i, c in enumerate(chunks))
    user = (
        f"[질문] {question}\n[질문의 대상 모델] {_models_line(models)}\n\n{context}\n\n"
        f"위 근거 중 질문에 답하는 데 필요한 근거 번호를 관련도가 높은 순서로 최대 {top}개 고르세요. "
        "질문 모델이 적용 모델에 없는 근거는 고르지 마세요."
    )
    out, usage = chat_json(
        [{"role": "system", "content": "당신은 검색 결과의 관련도를 매기는 평가자입니다."}, {"role": "user", "content": user}],
        RERANK_SCHEMA,
        max_output_tokens=600,
    )
    order: list[int] = []
    for n in out.get("ranking", []):
        if isinstance(n, int) and 1 <= n <= len(chunks) and (n - 1) not in order:
            order.append(n - 1)
    return order[:top], usage
