"""랩 사이트에 올린 그대로 (11/24 20시, 로컬 전용): mix-v2 + 빠른 설정 가이드 2종 + '빈 답변이면 추론 없이 재시도' 켬.
mix4-v2   : 가이드 추가 + 재시도 켬 (랩 사이트 작업과 같은 조건)
mix4-v2-g : 가이드만 추가 (재시도 끔) — 두 차이 중 어느 쪽 영향인지 나눠 보기
설명서 쪽 JSON 은 mix-v2 와 글자 하나 다르지 않다 (gen_srvchunks.pages_json). 가이드 쪽은 랩에 올린 srv_pages_4pdf.json 에서 그대로.
"""
import json
import sys

import gen_mix
from gen_mix import CMP, GEN, KEY, VARIANTS, WORK, Step, cfg_for, pages_json

SRV_RAW = gen_mix.Path(r"C:\dev\rag-agent-teamN\submission\data\raw")


def content_with_guides() -> str:
    base = json.loads(pages_json())
    up = json.loads((CMP / "lab_input" / "srv_pages_4pdf.json").read_text(encoding="utf-8"))
    guides = [p for p in up["pages"] if p["source_file"].startswith("QSG-")]
    return json.dumps({"pages": base["pages"] + guides}, ensure_ascii=False)


def main() -> None:
    names = sys.argv[1:] or ["mix4-v2", "mix4-v2-g"]
    content = content_with_guides()
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(SRV_RAW.glob("QSG-*.pdf"))
    print("PDF", [p.name for p in pdfs], f"입력 {len(content):,}자", flush=True)
    questions = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for name in names:
        cfg = cfg_for("srv-in-lab", content)
        cfg.prompt = VARIANTS["mix-v2"][0]
        cfg.generation = Step(op="openai", params={"model": GEN, "retry_without_reasoning": name == "mix4-v2"})
        cfg.validation = [Step(op="citations", params={"check_pages": False})]
        cfg = type(cfg).model_validate(cfg.model_dump(mode="json"))
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version} 조각 {built.chunk_count}개", flush=True)
        _run(name, cfg, built.index_version, questions)


def _run(name, cfg, index_version, questions):
    import time
    runner = gen_mix.runner
    with (CMP / "private_day1" / f"gen_lab-{name}-day1.jsonl").open("w", encoding="utf-8") as out:
        for i, q in enumerate(questions, start=1):
            t1 = time.perf_counter()
            status, error, diag = "ok", None, {}
            try:
                res = gen_mix.run_query(q["question"], cfg, index_version, "compare", openai_api_key=KEY, include_context=True)
                if res.get("error"):
                    raise RuntimeError(str(res["error"])[:300])
                g = res["generation"]
                usage = gen_mix.ProviderUsage(generation_calls=1, input_tokens=g.get("input_tokens", 0), output_tokens=g.get("output_tokens", 0))
                resp = runner._response(res, usage, GEN, gen_mix.EMB)
                retrieved = [{"doc": r["document_id"], "pages": r.get("pdf_pages") or [r["pdf_page"]]} for r in res.get("retrieval", [])[:10]]
                v = res.get("validation", {})
                diag = {"raw_answer": runner.LABEL_RE.sub("", g.get("answer") or "").strip(), "status": v.get("status"),
                        "declared": v.get("declared_insufficient"), "evidence": runner._evidence(res), "notes": g.get("notes")}
            except Exception as exc:  # noqa: BLE001
                status, error = "error", f"{type(exc).__name__}: {exc}"[:300]
                resp = {"answer": runner.ABSTAIN_ANSWER, "evidence": [], "abstained": True, "retrieved_chunk_ids": [], "usage": {"total_tokens": 0}}
                retrieved = []
            ms = round((time.perf_counter() - t1) * 1000)
            out.write(json.dumps({"id": q["id"], "status": status, "error": error, "ms": ms, "response": resp,
                                  "retrieved": retrieved, "diag": diag}, ensure_ascii=False) + "\n")
            out.flush()
            print(f"[{name}] {i}/{len(questions)} {q['id']} {status} {ms}ms", flush=True)


if __name__ == "__main__":
    main()
