"""파싱 A/B/C/D 비교 실험: 같은 PDF 를 네 파서로 전체 파싱해 쪽별 결과를 JSON 으로 남긴다.

    python scripts/experiments/parse_abc.py <출력 폴더> [pymupdf layout pdfplumber pymupdf4llm]

- 운영 DB·색인·캐시를 건드리지 않는다 (연산자 함수를 직접 부르고, 결과는 출력 폴더에만 쓴다).
- 파서 설정은 각 연산자의 기본값 그대로 쓴다 (Lab 에서 고를 때와 같은 조건).
- 출력에는 PDF 에서 뽑은 본문이 들어간다. 출력 폴더를 Git 에 넣지 않는다.
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import PipelineConfig  # noqa: E402
from app.core.chunking.stream import build_stream  # noqa: E402
from app.operators import get  # noqa: E402

PDFS = ROOT / "data" / "pdfs"
DOCS = ["inkjet_dcpt830dw.pdf", "laser_dcpl2508dw.pdf"]
PARSERS = {"A": "pymupdf", "B": "pdfplumber", "C": "pymupdf4llm", "D": "layout"}  # 실험설계서 P-A~P-D


def run(parser: str, pdf: Path) -> dict:
    op = get("parse", parser)
    params = op.parse({})
    t0 = time.perf_counter()
    try:
        document, pages = op.fn(pdf, params, None)
    except Exception:
        return {"parser": parser, "pdf": pdf.name, "fatal": traceback.format_exc()}
    seconds = time.perf_counter() - t0
    stream = build_stream(document, pages, PipelineConfig().chunking.skip_front_matter)
    by_page: dict[int, list[dict]] = {}
    for seg in stream.segments:
        by_page.setdefault(seg.pdf_page, []).append({
            "models": seg.models, "basis": seg.basis, "kind": seg.kind,
            "text": stream.text[seg.start:seg.end]})
    lines = Counter(ln.strip() for p in pages for ln in p.text.split("\n") if len(ln.strip()) >= 15)
    return {
        "parser": parser, "pdf": pdf.name, "sha256": document.sha256, "page_count": document.page_count,
        "document_models": document.document_models, "seconds": round(seconds, 2),
        "stats": {
            "pages_parsed": len(pages),
            "empty_pages": [p.pdf_page for p in pages if "empty_text" in p.errors],
            "error_pages": {p.pdf_page: p.errors for p in pages if [e for e in p.errors if e != "empty_text"]},
            "chars": sum(len(p.text) for p in pages),
            "tables": sum(len(p.tables) for p in pages),
            "blocks": sum(len(p.blocks) for p in pages),
            "segments": len(stream.segments),
            "repeated_long_lines": sum(n - 1 for n in lines.values() if n > 1),
        },
        "pages": [{"pdf_page": p.pdf_page, "printed_page": p.printed_page, "section_path": p.section_path,
                   "text": p.text, "errors": p.errors, "tables": [t.rows for t in p.tables],
                   "segments": by_page.get(p.pdf_page, [])} for p in pages],
    }


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[2:] or list(PARSERS.values())
    for name in DOCS:
        pdf = PDFS / name
        if not pdf.exists():
            print(f"[미검증] PDF 없음: {pdf}", flush=True)
            continue
        for parser in wanted:
            result = run(parser, pdf)
            (out / f"{parser}__{pdf.stem}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            summary = {k: result.get(k) for k in ("parser", "pdf", "seconds", "page_count")}
            stats = {k: v if not isinstance(v, (list, dict)) else len(v) for k, v in result.get("stats", {}).items()}
            print(json.dumps({**summary, **stats, "fatal": bool(result.get("fatal"))}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
