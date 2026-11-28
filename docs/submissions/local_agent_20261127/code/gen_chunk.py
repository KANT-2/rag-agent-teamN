"""청킹만 바꾼 시험 (11/24). 기준 = gen_lab.py 의 "랩 기본 · pymupdf" (69.29점) 와 다른 것은 청킹 설정뿐.

기준 청킹(랩 기본): 섹션 → 모델 블록 → 구분자 재귀 600자 / 겹침 100
시험 A: 쪽 경계 → 섹션 → 모델 블록 → 900자 / 겹침 0   → 작은 조각 병합(80)
시험 B: 쪽 경계 → 섹션 → 모델 블록 → 900자 / 겹침 150 → 작은 조각 병합(80)
파서(pymupdf, 표 추출 끔)·임베딩·검색(하이브리드)·문맥 5개·프롬프트·Runner 는 기준과 똑같다.
실행: 저장소 루트의 .venv\\Scripts\\python.exe gen_chunk.py
"""
import json
import sys
import time

import gen_lab  # 환경 설정(작업 폴더·키 읽기)을 그대로 재사용한다. 키 값은 출력하지 않는다.
from gen_lab import CMP, EMB, GEN, KEY, WORK, config
from app.config import ChunkingSpec
from app.observability.provider_usage import ProviderUsage
from app.pipeline.offline import build_index
from app.pipeline.online import run_query
from app.submission import runner


def chunking(overlap: int, model_blocks: bool = True) -> ChunkingSpec:
    steps = [{"op": "split_pages"}, {"op": "split_sections"}]
    if model_blocks:
        steps.append({"op": "split_model_blocks"})
    steps += [{"op": "recursive", "params": {"size": 900, "overlap": overlap}},
              {"op": "merge_small", "params": {"min_size": 80, "max_size": 900}}]
    return ChunkingSpec.model_validate({"skip_front_matter": True, "levels": [{"name": "chunk", "steps": steps}]})


# 시험 C: A 와 같고 '모델 블록 경계로 자르기'만 뺌 (랩 화면에서 표 머리와 값이 갈라지는 것을 확인함, 레이저 223·630쪽)
VARIANTS = {"topic900-o0": (0, True), "topic900-o150": (150, True), "topic900-o0-nomb": (0, False)}


def main() -> None:
    only = sys.argv[1:] or list(VARIANTS)
    questions = [json.loads(x) for x in (CMP / "submission" / "eval" / "practice_v1.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf"))
    for name in only:
        cfg = config("pymupdf", False, False)
        cfg.chunking = chunking(*VARIANTS[name])
        cfg = type(cfg).model_validate(cfg.model_dump(mode="json"))
        t0 = time.time()
        built = build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY, progress=lambda m: print(f"  [{name}] {m}", flush=True))
        print(f"[색인] {name}: {built.index_version} 조각 {built.chunk_count}개 ({round(time.time() - t0)}초)", flush=True)
        with (CMP / f"gen_lab-{name}.jsonl").open("w", encoding="utf-8") as out:
            for i, q in enumerate(questions, start=1):
                t1 = time.perf_counter()
                status, error = "ok", None
                try:
                    res = run_query(q["question"], cfg, built.index_version, "compare", openai_api_key=KEY, include_context=True)
                    if res.get("error"):
                        raise RuntimeError(str(res["error"])[:300])
                    g = res["generation"]
                    usage = ProviderUsage(generation_calls=1, input_tokens=g.get("input_tokens", 0), output_tokens=g.get("output_tokens", 0))
                    resp = runner._response(res, usage, GEN, EMB)
                    retrieved = [{"doc": r["document_id"], "pages": r.get("pdf_pages") or [r["pdf_page"]]} for r in res.get("retrieval", [])[:10]]
                except Exception as exc:  # noqa: BLE001
                    status, error = "error", f"{type(exc).__name__}: {exc}"[:300]
                    resp = {"answer": runner.ABSTAIN_ANSWER, "evidence": [], "abstained": True, "retrieved_chunk_ids": [], "usage": {"total_tokens": 0}}
                    retrieved = []
                ms = round((time.perf_counter() - t1) * 1000)
                out.write(json.dumps({"id": q["id"], "status": status, "error": error, "ms": ms, "response": resp, "retrieved": retrieved}, ensure_ascii=False) + "\n")
                out.flush()
                print(f"[{name}] {i}/{len(questions)} {q['id']} {status} {ms}ms", flush=True)


if __name__ == "__main__":
    main()
