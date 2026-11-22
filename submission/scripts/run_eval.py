"""실험 1번 = 설정 하나로 질문 세트 전체를 돌리고 채점해서 원본 기록을 남긴다 (서버 없이 agent 직접 호출).

  # 기준선 (지금 기본 설정)
  python scripts/run_eval.py --name baseline
  # 가설: 설정 한 가지만 바꿔서
  python scripts/run_eval.py --name rerank --set RETRIEVAL_MODE=rerank
  python scripts/run_eval.py --name ctx5 --set CONTEXT_K=5
  # 다른 질문 파일 (공개 DEV 10문항 등)
  python scripts/run_eval.py --name dev10 --questions eval/dev10.jsonl

바꿀 수 있는 설정 목록: rag_agent/config.py 의 EXPERIMENT_SETTINGS
결과: runs/<시각>_<이름>.jsonl (질문별 원본) + runs/<시각>_<이름>.summary.json (지표)
비교: python scripts/compare_runs.py runs/..._baseline.summary.json runs/..._rerank.summary.json

채점 (공식 점수 = 100 × (0.7 × Answer + 0.3 × Evidence) 를 흉내 낸 것, 공식 채점과 다를 수 있음)
- Answer: 근거 없음 문항은 거부하면 1. 정답형은 거부하면 0, 아니면 gpt-6-luna 심판이 정답과 비교해 1 / 0.5 / 0
- Evidence: 거부하지 않은 정답형 문항에서 evidence 쪽번호가 정답 쪽과 하나라도 맞으면 1
- Hit@5: 정답형 문항에서 retrieved_chunk_ids 상위 5개에 정답 쪽이 있으면 1 (점수에는 안 들어가는 참고 지표)
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
KST = timezone(timedelta(hours=9))

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "number", "enum": [0, 0.5, 1]}, "reason": {"type": "string"}},
    "required": ["score", "reason"],
    "additionalProperties": False,
}
JUDGE_SYSTEM = """당신은 프린터 기술지원 답변 채점자입니다. [정답]과 비교해 [답변]을 채점합니다.
1   : 정답의 핵심 사실(수치·단계·조건·어느 모델에 해당하는지)이 모두 맞고, 다른 모델의 정보와 섞이지 않음. 표현이 달라도 됨.
0.5 : 핵심의 일부만 맞거나, 맞는 내용에 틀린 내용이 섞임
0   : 틀림, 핵심 누락, "찾을 수 없다"는 식의 회피, 질문과 다른 모델의 내용으로 답함
정답에 없는 부가 설명은 틀린 내용이 아니면 감점하지 않습니다. reason 은 한 문장."""


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True, help="실험 이름 (예: baseline, rerank, ctx5)")
    ap.add_argument("--questions", default="eval/practice_v1.jsonl")
    ap.add_argument("--set", action="append", default=[], metavar="이름=값", help="실험 설정 덮어쓰기 (여러 번 가능)")
    ap.add_argument("--no-judge", action="store_true", help="LLM 채점 생략 (Answer 점수 없음)")
    ap.add_argument("--limit", type=int, help="앞에서 N문항만 (빠른 확인용)")
    return ap.parse_args()


def load_questions(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    items = [json.loads(x) for x in text.splitlines() if x.strip()] if path.suffix == ".jsonl" else json.loads(text)
    if isinstance(items, dict):
        items = items.get("questions", [])
    out = []
    for i, it in enumerate(items, 1):
        it = {"question": it} if isinstance(it, str) else dict(it)
        it.setdefault("id", f"Q{i:03d}")
        out.append(it)
    return out


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[max(0, min(len(s) - 1, int(round(p / 100 * len(s) + 0.5)) - 1))] if s else 0


def main() -> None:
    args = parse_args()
    # 설정 덮어쓰기는 rag_agent 를 불러오기 "전에" 환경변수로 넣어야 반영된다
    for kv in args.set:
        key, _, value = kv.partition("=")
        os.environ[key.strip()] = value.strip()

    from rag_agent.agent import answer_question
    from rag_agent.config import EXPERIMENT_SETTINGS, current_settings
    from rag_agent.llm import chat_json
    from rag_agent.response import finalize_response

    unknown = [kv.partition("=")[0] for kv in args.set if kv.partition("=")[0].strip() not in EXPERIMENT_SETTINGS]
    if unknown:
        sys.exit(f"모르는 설정: {unknown} (rag_agent/config.py 의 EXPERIMENT_SETTINGS 참고)")

    qpath = ROOT / args.questions
    items = load_questions(qpath)[: args.limit] if args.limit else load_questions(qpath)
    settings = current_settings()
    stamp = datetime.now(KST).strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "runs"
    out_dir.mkdir(exist_ok=True)
    run_path = out_dir / f"{stamp}_{args.name}.jsonl"
    print(f"[{args.name}] 질문 {len(items)}개 | 설정 {settings}")

    rows = []
    with run_path.open("w", encoding="utf-8") as f:
        for it in items:
            t0 = time.perf_counter()
            status = "ok"
            try:
                raw = answer_question(it["question"])
            except Exception as e:  # 실패도 지우지 않고 기록 (발제문 STEP 6)
                raw, status = {"meta": {"error": f"{type(e).__name__}: {e}"[:300]}}, "error"
            ms = round((time.perf_counter() - t0) * 1000)
            meta = raw.pop("meta", {}) if isinstance(raw, dict) else {}
            resp = finalize_response(raw)
            if ms > 60_000:
                status = "timeout"

            gold_pages = {(d, p) for d, p in it.get("gold_pages", [])}
            expect_abstain = bool(it.get("expect_abstain"))
            answerable = not expect_abstain and "gold_answer" in it
            ev_pages = {(e["document_id"], e["pdf_page"]) for e in resp["evidence"]}
            row = {"id": it["id"], "qtype": it.get("qtype"), "status": status, "ms": ms,
                   "abstained": resp["abstained"], "tokens": resp["usage"]["total_tokens"]}
            if meta.get("cache"):
                row["cache"] = meta["cache"]

            # Answer
            judge = None
            if status != "ok":
                row["answer_score"] = 0.0
            elif expect_abstain:
                row["answer_score"] = 1.0 if resp["abstained"] else 0.0
            elif resp["abstained"]:
                row["answer_score"] = 0.0
            elif answerable and not args.no_judge:
                judge = None
                for _attempt in range(2):  # 심판 응답이 비거나 깨지면 한 번 더 묻는다
                    try:
                        judge, _ = chat_json(
                            [{"role": "system", "content": JUDGE_SYSTEM},
                             {"role": "user", "content": f"[질문] {it['question']}\n[정답] {it['gold_answer']}\n[답변] {resp['answer']}"}],
                            JUDGE_SCHEMA, max_output_tokens=1200,
                        )
                        if judge.get("score") in (0, 0.5, 1):
                            break
                    except Exception as e:
                        judge = {"error": f"{type(e).__name__}: {e}"[:200]}
                if judge and judge.get("score") in (0, 0.5, 1):
                    row["answer_score"] = float(judge["score"])
                else:
                    row["judge_error"] = True  # 채점 실패 문항은 Answer 평균에서 빠지고 따로 센다
            # Evidence (거부하지 않은 정답형만)
            if answerable and gold_pages and not resp["abstained"] and status == "ok":
                row["evidence_hit"] = 1.0 if ev_pages & gold_pages else 0.0
            # Hit@5
            if answerable and gold_pages:
                top5 = resp["retrieved_chunk_ids"][:5]
                row["hit5"] = 1.0 if any(cid.startswith(f"{d}#p{p}#") for d, p in gold_pages for cid in top5) else 0.0

            rows.append(row)
            f.write(json.dumps({**row, "question": it["question"], "gold_answer": it.get("gold_answer"),
                                "gold_pages": it.get("gold_pages"), "judge": judge, "response": resp, "meta": meta},
                               ensure_ascii=False) + "\n")
            mark = {1.0: "O", 0.5: "△", 0.0: "X"}.get(row.get("answer_score"), "-")
            print(f"  {mark} {it['id']} {ms:>6}ms 거부={resp['abstained']!s:<5} [{it.get('qtype', '')}] {it['question'][:40]}")

    def mean(key, subset=None):
        vals = [r[key] for r in (subset or rows) if key in r]
        return (sum(vals) / len(vals), len(vals)) if vals else (None, 0)

    answer, n_ans = mean("answer_score")
    if args.no_judge:  # 채점을 껐으면 근거 없음 문항만 점수가 있어서 Answer·점수는 비운다
        answer = None
    evidence, n_ev = mean("evidence_hit")
    hit5, n_hit = mean("hit5")
    no_ev = [r for it, r in zip(items, rows) if it.get("expect_abstain")]
    answerable_rows = [r for it, r in zip(items, rows) if not it.get("expect_abstain")]
    lat = [r["ms"] for r in rows if r["status"] == "ok"]
    by_type: dict[str, list] = {}
    for r in rows:
        if "answer_score" in r:
            by_type.setdefault(r["qtype"] or "기타", []).append(r["answer_score"])

    summary = {
        "name": args.name,
        "run_file": run_path.name,
        "questions": args.questions,
        "n": len(rows),
        "settings": settings,
        "answer_acc": answer,
        "evidence_acc": evidence,
        "composite": None if answer is None or evidence is None else round(100 * (0.7 * answer + 0.3 * evidence), 2),
        "hit_at_5": hit5,
        "no_evidence_refusal": f"{sum(r['abstained'] for r in no_ev)}/{len(no_ev)}",
        "unjust_refusals": sum(r["abstained"] for r in answerable_rows),
        "errors": sum(r["status"] != "ok" for r in rows),
        "judge_errors": sum(bool(r.get("judge_error")) for r in rows),
        "latency_ms": {"avg": round(sum(lat) / len(lat)) if lat else None, "p50": pct(lat, 50), "p95": pct(lat, 95)},
        "tokens_per_question": round(sum(r["tokens"] for r in rows) / len(rows)) if rows else 0,
        "answer_by_type": {k: round(sum(v) / len(v), 3) for k, v in by_type.items()},
        "cache": {
            kind: {
                "n": len(sel),
                "avg_ms": round(sum(r["ms"] for r in sel) / len(sel)) if sel else None,
                "tokens_per_question": round(sum(r["tokens"] for r in sel) / len(sel)) if sel else None,
            }
            for kind in ("hit", "miss")
            for sel in [[r for r in rows if r.get("cache") == kind]]
        },
        "counts": {"answer": n_ans, "evidence": n_ev, "hit5": n_hit},
        "created_at": datetime.now(KST).isoformat(timespec="seconds"),
    }
    sum_path = run_path.with_suffix(".summary.json")
    sum_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    fmt = lambda v: "-" if v is None else f"{v:.3f}"  # noqa: E731
    print(
        f"[{args.name}] 점수(추정) {summary['composite']} | Answer {fmt(answer)} Evidence {fmt(evidence)} "
        f"Hit@5 {fmt(hit5)} | 근거없음 거부 {summary['no_evidence_refusal']} 부당거부 {summary['unjust_refusals']} "
        f"| 평균 {summary['latency_ms']['avg']}ms P95 {summary['latency_ms']['p95']}ms | 토큰 {summary['tokens_per_question']}"
    )
    print(f"→ {sum_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
