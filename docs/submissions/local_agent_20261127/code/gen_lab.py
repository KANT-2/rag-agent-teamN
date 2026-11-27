"""정민님 랩 파이프라인으로 연습 38문항 답 만들기 (공식 Runner 와 같은 응답 모양). 채점은 judge_all.py 가 한다.

변형 4개 = 파서 2종(pymupdf 기본, pymupdf4llm+표 = 팀이 쓴 설정) × 설정 2종(랩 기본, 랩 + 이식한 기능)
- 임베딩 text-embedding-3-small, 생성 gpt-6-luna (공식 모델). 검색은 하이브리드(벡터+BM25, RRF).
- "랩 기본": 문맥 5개, 후처리 없음 (랩 화면 기본값)
- "이식": 문맥 8개 + 다른 모델 조각 2개 덧붙이기 (우리 서버 설정과 같게)
실행: 저장소 루트에서 .venv\\Scripts\\python.exe gen_lab.py   (환경변수 OPENAI_API_KEY 필요)
작업 폴더(labdata)는 이 스크립트 옆에 따로 만든다 — 저장소의 DB·산출물은 건드리지 않는다.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

CMP = Path(__file__).resolve().parent
WORK = CMP / os.environ.get("LAB_WORK", "labdata")  # 다른 코드 판본으로 돌릴 때는 작업 폴더를 따로 (색인·캐시 섞임 방지)
(WORK / "data" / "pdfs").mkdir(parents=True, exist_ok=True)
(WORK / "data" / "eval").mkdir(parents=True, exist_ok=True)
for pdf in (CMP / "submission" / "data" / "raw").glob("*.pdf"):
    target = WORK / "data" / "pdfs" / pdf.name
    if not target.exists():
        shutil.copy2(pdf, target)
os.environ.update(RAG_SKIP_DOTENV="1", RAG_DATA_DIR=str(WORK / "data"), RAG_ARTIFACT_DIR=str(WORK / "artifacts"),
                  RAG_DB_PATH=str(WORK / "artifacts" / "lab.sqlite3"), OPENAI_MODEL="gpt-6-luna")
os.environ.pop("QDRANT_URL", None)
# 형준님이 넣어 둔 키 파일을 프로그램이 직접 읽는다 (값은 출력하지 않음)
for _line in Path(r"C:\dev\rag-agent-teamN\submission\.env").read_text(encoding="utf-8").splitlines():
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        if _k.strip() == "OPENAI_API_KEY":
            os.environ.setdefault("OPENAI_API_KEY", _v.strip().strip('"').strip("'"))
KEY = os.environ.get("OPENAI_API_KEY")
if not KEY:
    sys.exit("OPENAI_API_KEY 가 없습니다")
sys.path.insert(0, os.environ.get("LAB_REPO", r"C:\dev\rag-agent-teamN"))

from app.config import IndexSpec, PipelineConfig, Step  # noqa: E402
from app.observability.provider_usage import ProviderUsage  # noqa: E402
from app.pipeline.offline import build_index  # noqa: E402
from app.pipeline.online import run_query  # noqa: E402
from app.pipeline.presets import apply_quick  # noqa: E402
from app.submission import runner  # noqa: E402

GEN, EMB = "gpt-6-luna", "text-embedding-3-small"
PARSERS = {"pymupdf": ("pymupdf", False), "pymupdf4llm": ("pymupdf4llm", True)}


def config(parser: str, tables: bool, ported: bool) -> PipelineConfig:
    cfg = PipelineConfig(
        parse=Step(op=parser, params={"extract_tables": tables, "extract_images": False, "extract_links": False}),
        indexes=[IndexSpec(embedder=Step(op="openai", params={"model": EMB}))],
        generation=Step(op="openai", params={"model": GEN}),
    )
    cfg = apply_quick(cfg, method="hybrid")
    if ported:
        cfg.post = [Step(op="cross_model", params={"k": 2})]
        cfg.context = Step(op="budget", params={"top_k": 8, "max_tokens": 6000})
    return PipelineConfig.model_validate(cfg.model_dump(mode="json"))


def main() -> None:
    questions = [json.loads(x) for x in (CMP / "submission" / "eval" / "practice_v1.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf"))
    for pname, (parser, tables) in PARSERS.items():
        t0 = time.time()
        built = build_index(config(parser, tables, False), "compare", pdfs=pdfs, openai_api_key=KEY,
                            progress=lambda m: print(f"  [{pname}] {m}", flush=True))
        print(f"[색인] {pname}: {built.index_version} 조각 {built.chunk_count}개 ({round(time.time() - t0)}초)", flush=True)
        for variant, ported in (("기본", False), ("이식", True)):
            cfg = config(parser, tables, ported)
            name = f"lab-{pname}-{'port' if ported else 'base'}"
            with (CMP / f"gen_{name}.jsonl").open("w", encoding="utf-8") as out:
                for i, q in enumerate(questions, start=1):
                    t1 = time.perf_counter()
                    status, error = "ok", None
                    try:
                        res = run_query(q["question"], cfg, built.index_version, "compare", openai_api_key=KEY,
                                        include_context=True)
                        if res.get("error"):
                            raise RuntimeError(str(res["error"])[:300])
                        g = res["generation"]
                        usage = ProviderUsage(generation_calls=1, input_tokens=g.get("input_tokens", 0),
                                              output_tokens=g.get("output_tokens", 0))
                        resp = runner._response(res, usage, GEN, EMB)
                        retrieved = [{"doc": r["document_id"], "pages": r.get("pdf_pages") or [r["pdf_page"]]}
                                     for r in res.get("retrieval", [])[:10]]
                    except Exception as exc:  # noqa: BLE001
                        status, error = "error", f"{type(exc).__name__}: {exc}"[:300]
                        resp = {"answer": runner.ABSTAIN_ANSWER, "evidence": [], "abstained": True,
                                "retrieved_chunk_ids": [], "usage": {"total_tokens": 0}}
                        retrieved = []
                    ms = round((time.perf_counter() - t1) * 1000)
                    out.write(json.dumps({"id": q["id"], "status": status, "error": error, "ms": ms, "response": resp,
                                          "retrieved": retrieved}, ensure_ascii=False) + "\n")
                    out.flush()
                    print(f"[{name}] {i}/{len(questions)} {q['id']} {status} {ms}ms", flush=True)


if __name__ == "__main__":
    main()
