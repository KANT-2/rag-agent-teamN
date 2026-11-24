"""파싱 P2: 파서만 바꾸고 청킹·검색·질문은 고정한 채 정답 쪽 검색 성능을 비교한다 (유료 API·모델 다운로드 없음).

    python scripts/experiments/parse_retrieval.py <dev_questions.jsonl> <출력.json> layout pymupdf

고정: 청킹 = PipelineConfig 기본값(섹션 → 모델 블록 → recursive), 검색 = BM25(kiwi, k1 1.5, b 0.75, lucene),
      두 PDF 를 한 색인에, top 5. 질문의 target_model 로 기본 파이프라인과 같은 모델 필터(청크 적용 모델 ∩ 대상 모델)를 켠
      경우와 끈 경우를 모두 잰다.
지표: Hit@5, MRR@5 (정답 = source_file + pdf_page), 상위 5개 중 대상 모델이 적용 모델에 없는 청크 수(모델 혼입),
      정답 쪽 청크가 있는데 모델 필터로 모두 가려진 질문 수.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import PipelineConfig  # noqa: E402
from app.core.chunking.stream import build_stream  # noqa: E402
from app.core.retrieval.bm25 import BM25Index  # noqa: E402
from app.core.retrieval.tokenizer import tokenize, tokenize_many  # noqa: E402
from app.operators import get  # noqa: E402
from app.pipeline.chunk_levels import build_levels  # noqa: E402

DOCS = ["inkjet_dcpt830dw.pdf", "laser_dcpl2508dw.pdf"]
TOP_K = 5


def chunks_for(parser: str) -> list:
    cfg = PipelineConfig()
    op = get("parse", parser)
    out = []
    for name in DOCS:
        document, pages = op.fn(ROOT / "data" / "pdfs" / name, op.parse({}), None)
        out += build_levels(build_stream(document, pages, cfg.chunking.skip_front_matter), cfg.chunking)
    return out


def evaluate(parser: str, questions: list[dict]) -> dict:
    t0 = time.perf_counter()
    chunks = chunks_for(parser)
    index = BM25Index([c.chunk_id for c in chunks], tokenize_many([c.text for c in chunks], "kiwi"))
    build_s = time.perf_counter() - t0
    result = {"parser": parser, "chunks": len(chunks), "build_seconds": round(build_s, 1), "modes": {}}
    for mode in ("model_filter", "no_filter"):
        rows = []
        for q in questions:
            gold = {(q["gold_source_file"], p) for p in q["gold_pdf_pages"]}
            want = q["target_model"]
            allowed = ({i for i, c in enumerate(chunks) if want in c.applicable_models}
                       if mode == "model_filter" else None)
            hits = index.search(tokenize(q["question"], "kiwi"), TOP_K, allowed)
            ranked = [chunks[h["idx"]] for h in hits]
            rank = next((r for r, c in enumerate(ranked, 1) if any((c.source_file, p) in gold for p in c.pdf_pages)), None)
            gold_chunks = [c for c in chunks if any((c.source_file, p) in gold for p in c.pdf_pages)]
            hidden = bool(gold_chunks) and allowed is not None and not any(want in c.applicable_models for c in gold_chunks)
            rows.append({"question_id": q["question_id"], "rank": rank,
                         "wrong_model_in_top5": sum(1 for c in ranked if want not in c.applicable_models),
                         "gold_hidden_by_filter": hidden,
                         "top5": [f"{c.source_file.split('_')[0]}:{c.pdf_pages}:{'/'.join(c.applicable_models)[:60]}"
                                  for c in ranked]})
        n = len(rows)
        result["modes"][mode] = {
            "hit@5": round(sum(1 for r in rows if r["rank"]) / n, 3),
            "mrr@5": round(sum(1 / r["rank"] for r in rows if r["rank"]) / n, 3),
            "wrong_model_chunks_in_top5": sum(r["wrong_model_in_top5"] for r in rows),
            "gold_hidden_by_filter": sum(r["gold_hidden_by_filter"] for r in rows),
            "rows": rows}
    return result


def main() -> None:
    questions = [json.loads(line) for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.strip()]
    out = [evaluate(parser, questions) for parser in sys.argv[3:]]
    Path(sys.argv[2]).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in out:
        for mode, m in r["modes"].items():
            print(f"{r['parser']:10} {mode:12} n={len(questions)} Hit@5={m['hit@5']} MRR@5={m['mrr@5']} "
                  f"모델혼입(top5 청크)={m['wrong_model_chunks_in_top5']} 필터로_정답숨김={m['gold_hidden_by_filter']} "
                  f"청크={r['chunks']} 색인구축={r['build_seconds']}s")


if __name__ == "__main__":
    main()
