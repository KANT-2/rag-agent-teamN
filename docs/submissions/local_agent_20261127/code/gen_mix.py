"""좋은 것 섞기 (11/24 저녁, 팀 main 4cba7d9, 로컬 전용): 우리 서버 조각 + 랩 검색·Runner + 낮에 만든 프롬프트.
기준은 srv-in-lab (우리 서버 조각, 프롬프트 v1) = 86.31. 여기서 프롬프트만 바꾼다. 페이지 일치 검사는 설정으로 끔.
mix-v2 / mix-con (v2+메모) / mix-v3 (메모+자기 점검) / mix-v31 (v3 + '해당 안 됨' 충돌 수정)
"""
import ast
import json
import os
import re
import sys
import time
from pathlib import Path

import gen_lab  # noqa: F401
from gen_lab import CMP, EMB, GEN, KEY, WORK
from gen_srvchunks import cfg_for, pages_json

from app.config import Step, get_settings
from app.core.generation.providers import get_provider
from app.observability.provider_usage import ProviderUsage
from app.operators import operator
from app.operators.answer_ops import GenParams
from app.pipeline.offline import build_index
from app.pipeline.online import run_query
from app.submission import runner

# 낮에 쓴 프롬프트 글을 gen_prompt.py 에서 그대로 가져온다 (글자 하나 안 바꿈)
_src = ast.parse((CMP / "gen_prompt.py").read_text(encoding="utf-8"))
_env: dict = {}
for node in _src.body:
    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in (
            "RULES_V2", "CON_ADD", "CHECK_ADD", "CHECK_ADD_31", "USER_T"):
        exec(compile(ast.Module([node], []), "gen_prompt.py", "exec"), _env)  # noqa: S102


def _con_generate(messages, p: GenParams, ctx):
    """메모·점검을 떼고 [답변] 아래만 답으로 쓴다. 토큰 사용량은 메모를 포함한 실제 값 그대로."""
    base_url, api_key = get_settings().openai_endpoint(ctx.openai_api_key)
    r = get_provider("openai", api_key=api_key, base_url=base_url).generate(
        messages, p.model, p.temperature, p.max_output_tokens, retry_without_reasoning=p.retry_without_reasoning)
    text = r.text or ""
    m = re.search(r"\[답변\]\s*", text)
    return {"text": text[m.end():].strip() if m else text.strip(), "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
            "latency_ms": r.latency_ms, "request": r.request, "notes": [*r.notes, "chain-of-note: 메모 제거"], "raw": r.raw, "cost_usd": None}


operator("generate", "openai_con", "OpenAI + 메모 제거 (시험용)", GenParams, "Chain-of-Note 시험용",
         cache="llm_generation", trace_name="llm_generation", provider_scoped=True)(_con_generate)

R, C, K, K31, U = (_env[k] for k in ("RULES_V2", "CON_ADD", "CHECK_ADD", "CHECK_ADD_31", "USER_T"))
GEN_PLAIN = Step(op="openai", params={"model": GEN})
VARIANTS = {
    "mix-v2": (Step(op="custom", params={"system": R, "user_template": U}), GEN_PLAIN),
    "mix-con": (Step(op="custom", params={"system": R + C, "user_template": U}), Step(op="openai_con", params={"model": GEN, "max_output_tokens": 2000})),
    "mix-v3": (Step(op="custom", params={"system": R + C + K, "user_template": U}), Step(op="openai_con", params={"model": GEN, "max_output_tokens": 2500})),
    "mix-v31": (Step(op="custom", params={"system": R + C + K31, "user_template": U}), Step(op="openai_con", params={"model": GEN, "max_output_tokens": 2500})),
}


def main() -> None:
    names = sys.argv[1:] or list(VARIANTS)
    content = pages_json()
    questions = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf"))
    for name in names:
        cfg = cfg_for("srv-in-lab", content)
        cfg.prompt, cfg.generation = VARIANTS[name]
        cfg.validation = [Step(op="citations", params={"check_pages": False})]
        cfg = type(cfg).model_validate(cfg.model_dump(mode="json"))
        built = build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version}", flush=True)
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
