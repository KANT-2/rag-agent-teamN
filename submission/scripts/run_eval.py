"""질문 묶음을 검색 구성별로 돌려 원본 기록을 남긴다 (서버 없이 agent 를 직접 호출).

  python scripts/run_eval.py --modes vector,hybrid,rerank
  python scripts/run_eval.py --questions dev_questions.json --modes hybrid

결과: runs/<시각>_<구성>.jsonl (질문별 답변·근거·검색 후보·재정렬 전후·지연·토큰)
질문 파일에 "gold_pages": [["MAN-LASER-CVL2508", 622], ...] 가 있으면 Hit@5 도 계산한다.
"""

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag_agent.agent import answer_question  # noqa: E402
from rag_agent.response import finalize_response  # noqa: E402

KST = timezone(timedelta(hours=9))

SAMPLE = [
    {"question": "MFC-L2805DW의 피크 소비 전력은 얼마입니까?", "gold_pages": [["MAN-LASER-CVL2508", 622]]},
    {"question": "용지 걸림이 발생했을 때 해결 방법을 알려 주세요."},
    {"question": "HL-L2464DW 토너 카트리지 교체 방법은?"},
    {"question": "DCP-T830DW와 DCP-T835DW의 차이는 무엇인가요?"},
    {"question": "MFC-T930DW의 출시 가격은 얼마인가요?", "expect_abstain": True},
]


def load(path: str | None) -> list[dict]:
    if not path:
        return SAMPLE
    text = Path(path).read_text(encoding="utf-8-sig")
    items = [json.loads(x) for x in text.splitlines() if x.strip()] if path.endswith(".jsonl") else json.loads(text)
    if isinstance(items, dict):
        items = items.get("questions", [])
    return [{"question": it} if isinstance(it, str) else it for it in items]


def hit_at(ids: list[str], gold: list, k: int = 5) -> bool | None:
    if not gold:
        return None
    pages = {f"{d}#p{p}#" for d, p in gold}
    return any(any(cid.startswith(g) for g in pages) for cid in ids[:k])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions")
    ap.add_argument("--modes", default="hybrid")
    args = ap.parse_args()
    items = load(args.questions)
    out_dir = ROOT / "runs"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now(KST).strftime("%Y%m%d-%H%M%S")

    for mode in args.modes.split(","):
        path = out_dir / f"{stamp}_{mode}.jsonl"
        lat, hits, toks = [], [], []
        with path.open("w", encoding="utf-8") as f:
            for i, it in enumerate(items, 1):
                q = it["question"]
                t0 = time.perf_counter()
                status = "ok"
                try:
                    raw = answer_question(q, mode=mode)
                except Exception as e:  # 기록은 남기고 계속
                    raw, status = {"meta": {"error": f"{type(e).__name__}: {e}"[:300]}}, "error"
                ms = round((time.perf_counter() - t0) * 1000)
                meta = raw.pop("meta", {}) if isinstance(raw, dict) else {}
                resp = finalize_response(raw)
                h = hit_at(resp["retrieved_chunk_ids"], it.get("gold_pages"))
                lat.append(ms)
                toks.append(resp["usage"]["total_tokens"])
                if h is not None:
                    hits.append(h)
                rec = {"i": i, "mode": mode, "status": status, "ms": ms, "hit@5": h, **it, "response": resp, "meta": meta}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                ev = ", ".join(f"p{e['pdf_page']}" for e in resp["evidence"])
                print(f"[{mode}] {i:>3} {ms:>6}ms 거부={resp['abstained']!s:<5} 근거=[{ev}] | {q[:28]}")
                print(f"        → {resp['answer'][:160].replace(chr(10), ' / ')}")
        lat_sorted = sorted(lat)
        p95 = lat_sorted[min(len(lat_sorted) - 1, int(round(0.95 * len(lat_sorted) + 0.5)) - 1)]
        summary = f"[{mode}] 평균 {sum(lat) / len(lat):.0f}ms, P95 {p95}ms, 문항당 토큰 {sum(toks) / len(toks):.0f}"
        if hits:
            summary += f", Hit@5 {sum(hits)}/{len(hits)}"
        print(summary, "→", path.name)


if __name__ == "__main__":
    main()
