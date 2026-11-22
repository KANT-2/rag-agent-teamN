"""두 실험 결과를 비교해서 공유·PPT 용 마크다운 보고서를 만든다.

  python scripts/compare_runs.py runs/<기준>.summary.json runs/<실험>.summary.json --out experiments/EXP-001-rerank/report.md

보고서: 지표 비교표 + 좋아진 문항 / 나빠진 문항 (가설이 맞았는지, 발표용 사례 고르기)
"""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

METRICS = [
    ("composite", "점수(추정) = 100×(0.7×Answer+0.3×Evidence)", True),
    ("answer_acc", "Answer Accuracy", True),
    ("evidence_acc", "Evidence Accuracy", True),
    ("hit_at_5", "Hit@5 (참고)", True),
    ("unjust_refusals", "부당 거부 수", False),
    ("errors", "오류·시간초과 수", False),
    ("tokens_per_question", "문항당 토큰 (참고)", False),
]


def load(summary_path: Path) -> tuple[dict, dict]:
    s = json.loads(summary_path.read_text(encoding="utf-8"))
    rows = {}
    with (summary_path.parent / s["run_file"]).open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            rows[r["id"]] = r
    return s, rows


def fmt(v) -> str:
    if v is None:
        return "-"
    return f"{v:.3f}" if isinstance(v, float) and v <= 1 else str(v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("variant")
    ap.add_argument("--out")
    args = ap.parse_args()
    (b, brows), (v, vrows) = load(Path(args.base)), load(Path(args.variant))

    changed = {k: (b["settings"].get(k), val) for k, val in v["settings"].items() if b["settings"].get(k) != val}
    lines = [f"# 실험 비교: {b['name']} → {v['name']}", ""]
    lines.append(f"- 질문 세트: `{v['questions']}` ({v['n']}문항), 기준 `{b['run_file']}` / 실험 `{v['run_file']}`")
    lines.append("- 바꾼 설정: " + (", ".join(f"`{k}` {o} → {n}" for k, (o, n) in changed.items()) or "없음 (같은 설정 재실행)"))
    lines += ["", f"| 지표 | {b['name']} | {v['name']} | 차이 |", "| --- | --- | --- | --- |"]
    for key, label, higher_better in METRICS:
        bv, vv = b.get(key), v.get(key)
        diff = ""
        if isinstance(bv, (int, float)) and isinstance(vv, (int, float)):
            d = vv - bv
            good = d > 0 if higher_better else d < 0
            if isinstance(d, float):
                diff = f"{d:+.3f}" if abs(d) <= 1 and key != "composite" else f"{d:+.2f}"
            else:
                diff = f"{d:+}"
            diff += " ✅" if d and good else (" ⚠️" if d else "")
        lines.append(f"| {label} | {fmt(bv)} | {fmt(vv)} | {diff} |")
    bl, vl = b["latency_ms"], v["latency_ms"]
    lines.append(f"| 평균 / P95 지연 ms (참고) | {bl['avg']} / {bl['p95']} | {vl['avg']} / {vl['p95']} | |")
    lines.append(f"| 근거 없음 올바른 거부 | {b['no_evidence_refusal']} | {v['no_evidence_refusal']} | |")

    types = sorted(set(b["answer_by_type"]) | set(v["answer_by_type"]))
    lines += ["", "## 유형별 Answer", "", f"| 유형 | {b['name']} | {v['name']} |", "| --- | --- | --- |"]
    for t in types:
        lines.append(f"| {t} | {fmt(b['answer_by_type'].get(t))} | {fmt(v['answer_by_type'].get(t))} |")

    better, worse = [], []
    for qid, vr in vrows.items():
        br = brows.get(qid)
        if not br or "answer_score" not in br or "answer_score" not in vr:
            continue
        d = vr["answer_score"] - br["answer_score"]
        (better if d > 0 else worse if d < 0 else []).append((qid, br, vr))

    def case(qid, br, vr):
        bp = [e["pdf_page"] for e in br["response"]["evidence"]]
        vp = [e["pdf_page"] for e in vr["response"]["evidence"]]
        return (
            f"- **{qid}** [{vr.get('qtype')}] {vr['question']}\n"
            f"  - 정답: {vr.get('gold_answer')} (정답 쪽 {[p for _, p in vr.get('gold_pages') or []]})\n"
            f"  - {b['name']} ({br['answer_score']}, 근거 쪽 {bp}): {br['response']['answer'][:200]}\n"
            f"  - {v['name']} ({vr['answer_score']}, 근거 쪽 {vp}): {vr['response']['answer'][:200]}"
        )

    lines += ["", f"## 좋아진 문항 ({len(better)})", ""] + [case(*x) for x in better]
    lines += ["", f"## 나빠진 문항 ({len(worse)})", ""] + [case(*x) for x in worse]
    lines += ["", "> 점수는 연습 세트·LLM 심판 기준 추정치입니다. 공식 점수와 다를 수 있습니다."]
    report = "\n".join(lines) + "\n"
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"저장: {out}")
    print(report)


if __name__ == "__main__":
    main()
