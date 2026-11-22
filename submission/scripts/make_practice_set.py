"""공통 연습 질문 세트 만들기 (eval/practice_v1.jsonl).

공개 DEV 10문항만으로는 실험 차이를 가리기 어려워서, 설명서 조각에서 연습 문제를 자동으로 만든다.
비공개 평가 구성(기본·사양 / 절차·설정·오류 / 유사 제품 기능 구분 / 근거 없음)을 흉내 낸다.

주의
- gpt-6-luna 가 만든 문제라 틀린 정답이 섞일 수 있다. 팀원이 보면서 고치면 된다 (파일은 사람이 읽기 쉬운 JSONL).
- 우리 조각에서 뽑았기 때문에 실제 평가보다 검색이 쉽게 나올 수 있다 → 절대 점수보다 "실험 전후 차이"를 볼 것.
- seed 가 고정이라 다시 돌리면 같은 조각을 고른다 (LLM 문장은 조금 달라질 수 있음).

  python scripts/make_practice_set.py            # eval/practice_v1.jsonl 만들기
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag_agent.config import ABSTAIN_ANSWER, INDEX_DIR, TARGET_MODELS  # noqa: E402
from rag_agent.llm import chat_json  # noqa: E402

SEED = 42
N_BASIC_PER_DOC = 10  # 사양·절차 문제 (설명서마다)
N_DIFF_PER_DOC = 4  # 유사 제품 기능 구분 (설명서마다: 한 모델 2 + 두 모델 비교 2)
SKIP_WORDS = ("라이센스", "상표", "저작권", "표기법", "목차")

NO_EVIDENCE_TEMPLATES = [
    "{m}의 국내 출시 가격은 얼마인가요?",
    "{m}는 언제 출시되었나요?",
    "{m}를 가장 싸게 살 수 있는 쇼핑몰은 어디인가요?",
    "{m}와 캐논 프린터 중 어느 쪽이 사용자 평점이 더 높나요?",
    "{m}의 이번 달 할인 행사 내용을 알려 주세요.",
    "{m}의 중고 시세는 얼마 정도인가요?",
    "{m} 다음에 나올 후속 신제품은 무엇인가요?",
    "{m}의 국내 판매 순위는 몇 위인가요?",
    "{m}를 주문하면 배송은 며칠 걸리나요?",
    "{m} 구매 시 받을 수 있는 사은품은 무엇인가요?",
]

BASIC_SCHEMA = {
    "type": "object",
    "properties": {
        "skip": {"type": "boolean"},
        "qtype": {"type": "string", "enum": ["기본·사양", "절차·설정·오류"]},
        "question": {"type": "string"},
        "answer": {"type": "string"},
    },
    "required": ["skip", "qtype", "question", "answer"],
    "additionalProperties": False,
}
QUESTION_SCHEMA = {
    "type": "object",
    "properties": {"question": {"type": "string"}},
    "required": ["question"],
    "additionalProperties": False,
}
SYSTEM = "당신은 Brother 프린터 설명서로 기술지원 평가 문제를 만드는 출제자입니다. 한국어로 씁니다."


def load_chunks() -> list[dict]:
    with (INDEX_DIR / "chunks.jsonl").open(encoding="utf-8") as f:
        chunks = [json.loads(line) for line in f]
    return [c for c in chunks if len(c["text"]) >= 250 and not any(w in c["section"] + c["title"] for w in SKIP_WORDS)]


def spread_sample(rng: random.Random, chunks: list[dict], n: int) -> list[dict]:
    """대분류(경로 첫 칸)마다 돌아가며 골라서 한 주제에 몰리지 않게 한다."""
    groups: dict[str, list[dict]] = {}
    for c in chunks:
        groups.setdefault(c["section"].split(" > ")[0], []).append(c)
    for g in groups.values():
        rng.shuffle(g)
    keys = sorted(groups)
    rng.shuffle(keys)
    picked: list[dict] = []
    while len(picked) < n and any(groups.values()):
        for k in keys:
            if groups[k] and len(picked) < n:
                picked.append(groups[k].pop())
    return picked


def make_basic(c: dict, model: str) -> dict | None:
    user = (
        f"{c['header']}\n\n{c['text']}\n\n"
        f"위 설명서 조각만 보고 답할 수 있는 질문 1개와 정답을 만드세요.\n"
        f"- 질문에는 모델명 '{model}' 을 그대로 넣고, 실제 사용자가 물을 법한 자연스러운 문장으로.\n"
        f"- 표 안에 모델별로 값이 다르면 '{model}' 에 해당하는 값으로 정답을 쓰세요.\n"
        "- 정답은 핵심 사실(수치·단계·조건)만 1~3문장으로.\n"
        "- 그림 설명뿐이거나 좋은 질문을 만들기 어려우면 skip=true."
    )
    out, _ = chat_json([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], BASIC_SCHEMA)
    if out.get("skip") or model not in out.get("question", ""):
        return None
    return {"qtype": out["qtype"], "question": out["question"], "gold_answer": out["answer"]}


def phrase(instruction: str) -> str:
    out, _ = chat_json([{"role": "system", "content": SYSTEM}, {"role": "user", "content": instruction}], QUESTION_SCHEMA)
    return out["question"]


def main() -> None:
    rng = random.Random(SEED)
    chunks = load_chunks()
    items: list[dict] = []

    for doc in ("MAN-INKJET-CVT830", "MAN-LASER-CVL2508"):
        doc_models = [m for m, d in TARGET_MODELS.items() if d == doc]
        pool = [c for c in chunks if c["document_id"] == doc]

        # 1) 기본·사양 / 절차·설정·오류
        made = 0
        for c in spread_sample(rng, pool, N_BASIC_PER_DOC * 2):
            if made == N_BASIC_PER_DOC:
                break
            model = rng.choice(c["applicable_models"])
            q = make_basic(c, model)
            if q:
                items.append({**q, "models": [model], "gold_pages": [[doc, c["pdf_page"]]], "expect_abstain": False,
                              "source_chunk_id": c["chunk_id"]})
                made += 1
                print(f"  [{q['qtype']}] {q['question'][:60]}")

        # 2) 유사 제품 기능 구분: 관련 모델이 한정된 주제를 그 주제에 없는 같은 설명서 모델로 묻기
        restricted = [c for c in pool if c["model_restricted"] and 0 < len(c["applicable_models"]) < len(doc_models)]
        for j, c in enumerate(spread_sample(rng, restricted, N_DIFF_PER_DOC)):
            inside = c["applicable_models"]
            outside = rng.choice([m for m in doc_models if m not in inside])
            feature = c["subheading"] or c["title"]
            if j % 2 == 0:  # 한 모델: 이 기능이 해당되나?
                question = phrase(
                    f"주제: '{c['title']}' ({feature})\n내용 일부: {c['text'][:200]}\n"
                    f"사용자가 '{outside}' 에서 이 기능/절차를 쓸 수 있는지 묻는 자연스러운 질문 1개를 쓰세요. 모델명은 그대로."
                )
                gold = (f"설명서에서 '{c['title']}' 내용은 {', '.join(inside)} 에만 해당하며 {outside} 에는 해당하지 않습니다 "
                        f"(설명서상 {outside} 용 안내가 없음).")
                models = [outside]
            else:  # 두 모델 비교: 어느 쪽에 해당하나?
                a = rng.choice(inside)
                pair = [a, outside] if rng.random() < 0.5 else [outside, a]
                question = phrase(
                    f"주제: '{c['title']}' ({feature})\n내용 일부: {c['text'][:200]}\n"
                    f"사용자가 '{pair[0]}' 와 '{pair[1]}' 중 어느 모델에서 이 기능/절차를 쓸 수 있는지 묻는 자연스러운 질문 1개를 쓰세요. 모델명은 그대로."
                )
                gold = f"{a} 에 해당합니다. 설명서에서 '{c['title']}' 내용은 {', '.join(inside)} 에만 해당하고 {outside} 는 해당하지 않습니다."
                models = pair
            items.append({"qtype": "유사 제품 기능 구분", "question": question, "gold_answer": gold, "models": models,
                          "gold_pages": [[doc, c["pdf_page"]]], "expect_abstain": False, "source_chunk_id": c["chunk_id"]})
            print(f"  [기능 구분] {question[:60]}")

    # 3) 근거 없음
    all_models = list(TARGET_MODELS)
    for tpl in NO_EVIDENCE_TEMPLATES:
        m = rng.choice(all_models)
        items.append({"qtype": "근거 없음", "question": tpl.format(m=m), "gold_answer": ABSTAIN_ANSWER, "models": [m],
                      "gold_pages": [], "expect_abstain": True, "source_chunk_id": None})

    rng.shuffle(items)
    out = ROOT / "eval" / "practice_v1.jsonl"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for i, it in enumerate(items, 1):
            f.write(json.dumps({"id": f"P{i:03d}", **it, "origin": "synthetic gpt-6-luna (검토 전)"}, ensure_ascii=False) + "\n")
    counts: dict[str, int] = {}
    for it in items:
        counts[it["qtype"]] = counts.get(it["qtype"], 0) + 1
    print(f"저장: {out} ({len(items)}문항) {counts}")


if __name__ == "__main__":
    main()
