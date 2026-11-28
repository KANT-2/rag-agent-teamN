"""우리 서버 방식(파싱·청킹)을 랩 파이프라인에 넣어 보기 (11/24 저녁, 팀 main 4cba7d9). 로컬 전용.

우리 서버 조각(submission/index/chunks.jsonl, 설명서 2종)을 랩의 '직접 입력 (외부 PDF 분석)' 파싱 입력(pages JSON)으로 바꾼다:
  쪽마다 우리 조각 = 블록 1개 (본문, 적용 모델, 섹션 경로 = 우리 경로 + 제목). 우리 서버가 일부러 뺀 쪽은 '(색인 제외)' 한 줄.
청킹: 쪽 경계 → 섹션 → '구조 단위 (표 행·절차)' 900 (블록 경계·모델 범위 유지). 검색·문맥·프롬프트(v1)·Runner 는 랩 그대로.
srv-in-lab    : 색인 표현 = 섹션 경로 + 본문 (랩 기본)
srv-in-lab-m  : + '적용 모델' 줄 (우리 서버 머리말과 비슷하게)
"""
import json
import os
import sys
import time

import gen_lab  # noqa: F401
from gen_lab import CMP, EMB, GEN, KEY, WORK, config

import pymupdf
from app.config import ChunkingSpec, Step
from app.observability.provider_usage import ProviderUsage
from app.pipeline.offline import build_index
from app.pipeline.online import run_query
from app.submission import runner

QFILE = os.environ.get("QFILE", "private_day1/day1_dev.jsonl")
SRV_CHUNKS = r"C:\dev\rag-agent-teamN\submission\index\chunks.jsonl"


def pages_json() -> str:
    chunks = [json.loads(x) for x in open(SRV_CHUNKS, encoding="utf-8") if x.strip()]
    chunks = [c for c in chunks if c["document_id"].startswith("MAN-")]  # 랩 비교 조건(설명서 2종)과 맞춤
    by: dict[tuple, list] = {}
    for c in chunks:
        by.setdefault((c["document_id"], c["pdf_page"]), []).append(c)
    pages = []
    for pdf in sorted((WORK / "data" / "pdfs").glob("*.pdf")):
        did = pdf.stem
        with pymupdf.open(pdf) as d:
            n = d.page_count
        for p in range(1, n + 1):
            cs = by.get((did, p))
            if not cs:
                pages.append({"source_file": pdf.name, "pdf_page": p, "text": "(색인 제외)"})
                continue
            blocks = []
            for c in cs:
                path = [x for x in (c.get("section") or "").split(" > ") if x]
                if c.get("title") and (not path or path[-1] != c["title"]):
                    path.append(c["title"])
                if c.get("subheading") and c["subheading"] != c.get("title"):
                    path.append(c["subheading"])
                blocks.append({"kind": "paragraph", "text": c["text"], "applicable_models": c["applicable_models"],
                               "section_path": path or ["(없음)"]})
            pages.append({"source_file": pdf.name, "pdf_page": p, "section_path": blocks[0]["section_path"], "blocks": blocks})
    return json.dumps({"pages": pages}, ensure_ascii=False)


def cfg_for(name: str, content: str):
    cfg = config("pymupdf", False, False)
    cfg.parse = Step(op="manual", params={"content": content, "missing_pages": "error", "unmatched_files": "error",
                                          "extract_tables": False, "extract_images": False, "extract_links": False})
    cfg.chunking = ChunkingSpec.model_validate({"skip_front_matter": False, "levels": [{"name": "chunk", "steps": [
        {"op": "split_pages"}, {"op": "split_sections"}, {"op": "structured", "params": {"size": 900, "oversize": "keep"}}]}]})
    cfg.indexes[0].represent = Step(op="text", params={"section_path": True, "models": name.endswith("-m")})
    return type(cfg).model_validate(cfg.model_dump(mode="json"))


def main() -> None:
    names = sys.argv[1:] or ["srv-in-lab", "srv-in-lab-m"]
    content = pages_json()
    print(f"입력 JSON {len(content):,}자", flush=True)
    questions = [json.loads(x) for x in (CMP / QFILE).read_text(encoding="utf-8").splitlines() if x.strip()]
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf"))
    for name in names:
        cfg = cfg_for(name, content)
        t0 = time.time()
        built = build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY, progress=lambda m: print(f"  [{name}] {m}", flush=True))
        print(f"[색인] {name}: {built.index_version} 조각 {built.chunk_count}개 ({round(time.time() - t0)}초)", flush=True)
        with (CMP / "private_day1" / f"gen_lab-{name}-day1.jsonl").open("w", encoding="utf-8") as out:
            for i, q in enumerate(questions, start=1):
                t1 = time.perf_counter()
                status, error, diag = "ok", None, {}
                try:
                    res = run_query(q["question"], cfg, built.index_version, "compare", openai_api_key=KEY, include_context=True)
                    if res.get("error"):
                        raise RuntimeError(str(res["error"])[:300])
                    g = res["generation"]
                    usage = ProviderUsage(generation_calls=1, input_tokens=g.get("input_tokens", 0), output_tokens=g.get("output_tokens", 0))
                    resp = runner._response(res, usage, GEN, EMB)
                    retrieved = [{"doc": r["document_id"], "pages": r.get("pdf_pages") or [r["pdf_page"]]} for r in res.get("retrieval", [])[:10]]
                    v = res.get("validation", {})
                    diag = {"raw_answer": runner.LABEL_RE.sub("", g.get("answer") or "").strip(), "status": v.get("status"),
                            "declared": v.get("declared_insufficient"), "evidence": runner._evidence(res)}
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
