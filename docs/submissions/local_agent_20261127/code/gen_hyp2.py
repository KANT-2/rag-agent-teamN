"""코드 수정 가설 시험 (11/25 새벽, 로컬 전용 — 랩 저장소는 안 고친다). 기준 = v3.1s (랩 비교 B와 같은 설정, 88.88).
h2b : H2 (이웃 청크 확장 + 문맥 6000토큰) + 인용 쪽 고치기
      — 여러 쪽에 걸친 문맥을 인용하면, 그 라벨을 단 답 문장의 숫자·낱말이 가장 많이 든 쪽을 근거 쪽으로 적는다 (원래: 첫 쪽).
h3  : 질문 분해 (Self-Ask / Least-to-Most 식, 조건부) — 두 가지 이상을 묻는 질문만 하위 질문 2~3개로 나눠
      원래 질문 + 하위 질문마다 벡터 30 + BM25 30 → 전부 RRF(k=60). 한 가지만 묻는 질문은 원래 검색과 같다.
      분해에 쓴 토큰은 usage 에 그대로 더한다.
"""
import json
import re
import sys
import time

import gen_fusion  # noqa: F401  (embed 재사용)
import gen_hyp
import gen_mix
import gen_mix4
from gen_mix import CMP, EMB, GEN, KEY, WORK, Step

from pydantic import BaseModel, Field

import app.operators.answer_ops as answer_ops
from app.config import get_settings
from app.core.fusion.rrf import rrf_fuse
from app.core.generation.providers import get_provider
from app.core.retrieval.tokenizer import tokenize
from app.core.validation.citations import LABEL_RE
from app.observability.provider_usage import ProviderUsage
from app.operators import operator

# ---------------------------------------------------------------- H2b 인용 쪽 고치기
PAGE_TEXT: dict[tuple[str, int], str] = {}
_TOK = re.compile(r"\d+(?:[.,]\d+)*|[가-힣A-Za-z]{2,}")
_orig_validate = answer_ops.validate


def _sentences(answer: str, label: str) -> list[str]:
    """라벨 앞의 글(앞 라벨이나 줄바꿈 뒤부터)을 그 라벨의 문장으로 본다. 라벨이 마침표 뒤에 붙어도 된다."""
    out, start = [], 0
    for m in re.finditer(r"\[(C\d+)\]", answer):
        seg = answer[start:m.start()]
        seg = seg[seg.rfind("\n") + 1:] if seg.strip() else answer[max(0, answer.rfind("\n", 0, start)) + 0:m.start()]
        if m.group(1) == label:
            out.append(seg)
        start = m.end()
    return out


def validate_best_page(answer, labels, context, target_models=None, *, check_pages=True):
    rep = _orig_validate(answer, labels, context, target_models, check_pages=check_pages)
    by_id = {c.chunk_id: c for c in context}
    label_of = {cid: lab for lab, cid in labels.items()}
    for cit in rep.citations:
        ctx = by_id.get(cit.chunk_id)
        if not ctx or len(ctx.pdf_pages) < 2 or cit.chunk_id not in label_of:
            continue
        toks = {t for s in _sentences(answer, label_of[cit.chunk_id]) for t in _TOK.findall(LABEL_RE.sub("", s))}
        best = None
        for i, page in enumerate(ctx.pdf_pages):
            text = PAGE_TEXT.get((ctx.source_file, page), "")
            score = sum(3 if t[0].isdigit() else 1 for t in toks if t in text)
            if best is None or score > best[0]:
                best = (score, i, page)
        if best and best[0] > 0:
            cit.pdf_page = best[2]
            if len(ctx.printed_pages) > best[1]:
                cit.printed_page = ctx.printed_pages[best[1]]
    return rep


# ---------------------------------------------------------------- H3 질문 분해
DECOMP_FILE = CMP / "private_day1" / "decomp_cache.json"  # 어제 질문에서 나온 것이라 private_day1 에만 둔다
DECOMP = json.loads(DECOMP_FILE.read_text(encoding="utf-8")) if DECOMP_FILE.exists() else {}
EXTRA: dict[str, tuple[int, int]] = {}
DECOMPOSE = ("다음은 Brother 프린터 설명서에 대한 사용자 질문입니다. 질문이 서로 다른 사실 두 가지 이상을 함께 묻는지 판단하세요 "
             "(예: 서로 다른 모델 각각의 값, 서로 다른 동작·조건 각각의 값, '가능한가'와 '몇 개·몇 매인가'처럼 기능 여부와 수치). "
             "그렇다면 설명서 검색에 쓸 하위 질문 2~3개로 나누고, 하위 질문마다 질문에 나온 모델명을 그대로 넣어 혼자서도 뜻이 통하게 쓰세요. "
             "나눌 필요가 없으면 '하나' 한 단어만 쓰세요. 한 줄에 하나씩, 번호나 설명 없이 쓰세요.")


def decompose(question: str) -> list[str]:
    hit = DECOMP.get(question)
    if hit is None:
        base_url, api_key = get_settings().openai_endpoint(KEY)
        r = get_provider("openai", api_key=api_key, base_url=base_url).generate(
            [{"role": "system", "content": DECOMPOSE}, {"role": "user", "content": question}], GEN, None, 1200)
        lines = [re.sub(r"^[\-\d.)\s]+", "", x).strip() for x in (r.text or "").splitlines()]
        subs = [x for x in lines if len(x) > 4][:3]
        hit = {"subs": subs if len(subs) >= 2 else [], "tokens": [r.input_tokens, r.output_tokens]}
        DECOMP[question] = hit
        DECOMP_FILE.write_text(json.dumps(DECOMP, ensure_ascii=False, indent=1), encoding="utf-8")
    EXTRA[question] = tuple(hit["tokens"])
    return hit["subs"]


class DecompParams(BaseModel):
    index: str = Field("chunk")
    top_k: int | None = Field(30)
    weight: float = Field(1.0)


@operator("retrieve", "decomp_hybrid", "질문 분해 하이브리드 (시험용)", DecompParams, "두 가지 이상 묻는 질문만 나눠 검색",
          trace_name="decomp_hybrid", needs_embedding=True)
def decomp_hybrid(q, p: DecompParams, ctx):
    k = p.top_k or 30
    subs = decompose(q.raw_question)
    texts = [q.normalized, *subs]
    vecs = [ctx.query_vector(p.index)] + (gen_fusion.embed(subs) if subs else [])
    bm = ctx.idx.bm25(p.index, "kiwi", 1.5, 0.75, "lucene")
    ids = ctx.idx.indexes[p.index].chunk_ids  # 현재 랩 코드 이름 (예전 index_unit_ids)
    allowed = ctx.allowed_positions(p.index)
    lists = {}
    for i, (t, v) in enumerate(zip(texts, vecs)):
        hits, _ = ctx.vector_search(p.index, v, k, False)
        lists[f"dense{i}"] = [h["chunk_id"] for h in hits if h["chunk_id"] in ctx.idx.by_id]
        lists[f"bm25_{i}"] = [ids[h["idx"]] for h in bm.search(tokenize(t, "kiwi"), k, allowed)]
    fused = rrf_fuse(lists, k=60, weights={}, top_k=ctx.top_k)
    ctx.note["subs"] = subs
    return [ctx.result(f["chunk_id"], f["rrf_score"], f["final_rank"], "decomp_rrf", {"ranks": f["ranks"]}, index=p.index)
            for f in fused]


# ---------------------------------------------------------------- 가설① 출처 보존: 이웃을 따로 된 근거로
from app.operators import post_ops  # noqa: E402


class SepParams(BaseModel):
    window: int = Field(1)
    same_section: bool = Field(True)


@operator("post", "neighbors_separate", "이웃 청크를 따로 된 근거로 (시험용)", SepParams,
          "찾은 청크의 앞뒤 청크를 합치지 않고 각자 ID·쪽을 가진 근거로 문서 순서대로 넣는다", result_level="mixed")
def neighbors_separate(hits, p: SepParams, ctx):
    out, seen = [], set()
    for h in hits:
        unit = ctx.idx.by_id.get(h.chunk_id)
        if unit is None:
            if h.chunk_id not in seen:
                out.append(h)
                seen.add(h.chunk_id)
            continue
        siblings = [u for u in ctx.idx.level_units(unit.level) if u.document_id == unit.document_id]
        pos = next(i for i, u in enumerate(siblings) if u.chunk_id == unit.chunk_id)
        group = [u for u in siblings[max(0, pos - p.window): pos + p.window + 1]
                 if not p.same_section or u.section_path == unit.section_path]
        for u in group:  # 문서 순서 (앞 이웃 → 찾은 청크 → 뒤 이웃)
            if u.chunk_id in seen:
                continue
            seen.add(u.chunk_id)
            if u.chunk_id == h.chunk_id:
                out.append(h)
            else:
                out.append(post_ops._span_result(ctx, h, u.document_id, u.char_start, u.char_end, [u], u.chunk_id,
                                                 "neighbors_separate", [h.chunk_id], 0))
    return post_ops._renumber(out)


# ---------------------------------------------------------------- 실행
def variant(name: str, content: str):
    if name == "h2b":
        return gen_hyp.variant("h2-nb1", content)
    if name == "h2b-rep":  # H2b 그대로, 답 생성 캐시 끔 → 새로 생성해서 흔들림 확인
        d = gen_hyp.variant("h2-nb1", content).model_dump(mode="json")
        d["cache"]["llm_generation"] = "bypass"
        return type(gen_hyp.base_cfg(content)).model_validate(d)
    if name == "h2c":
        cfg = gen_hyp.base_cfg(content)
        cfg.post = [Step(op="neighbors_separate", params={"window": 1, "same_section": True})]
        cfg.context = Step(op="budget", params={"top_k": 15, "max_tokens": 6000})
        return type(cfg).model_validate(cfg.model_dump(mode="json"))
    cfg = gen_hyp.base_cfg(content)
    d = cfg.model_dump(mode="json")
    if name == "h3":
        d["retrieval"] = [{"name": "search", "retrievers": [{"op": "decomp_hybrid", "params": {"index": "chunk", "top_k": 30}}],
                           "fuse": None, "top_k": 10}]
    else:
        raise SystemExit(f"모르는 가설 {name}")
    return type(cfg).model_validate(d)


def run(name, cfg, index_version, questions):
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
                xi, xo = EXTRA.get(q["question"], (0, 0)) if name == "h3" else (0, 0)
                usage = ProviderUsage(generation_calls=1, input_tokens=g.get("input_tokens", 0) + xi, output_tokens=g.get("output_tokens", 0) + xo)
                resp = runner._response(res, usage, GEN, EMB)
                retrieved = [{"doc": r["document_id"], "pages": r.get("pdf_pages") or [r["pdf_page"]]} for r in res.get("retrieval", [])[:10]]
                v = res.get("validation", {})
                diag = {"raw_answer": runner.LABEL_RE.sub("", g.get("answer") or "").strip(), "status": v.get("status"),
                        "declared": v.get("declared_insufficient"), "evidence": runner._evidence(res),
                        "subs": (DECOMP.get(q["question"]) or {}).get("subs") if name == "h3" else None}
            except Exception as exc:  # noqa: BLE001
                status, error = "error", f"{type(exc).__name__}: {exc}"[:300]
                resp = {"answer": runner.ABSTAIN_ANSWER, "evidence": [], "abstained": True, "retrieved_chunk_ids": [], "usage": {"total_tokens": 0}}
                retrieved = []
            ms = round((time.perf_counter() - t1) * 1000)
            out.write(json.dumps({"id": q["id"], "status": status, "error": error, "ms": ms, "response": resp,
                                  "retrieved": retrieved, "diag": diag}, ensure_ascii=False) + "\n")
            out.flush()
            print(f"[{name}] {i}/{len(questions)} {q['id']} {status} {ms}ms", flush=True)


def main() -> None:
    names = sys.argv[1:] or ["h2b", "h3"]
    content = gen_mix4.content_with_guides()
    for page in json.loads(content)["pages"]:
        PAGE_TEXT[(page["source_file"], page["pdf_page"])] = "\n".join(b["text"] for b in page.get("blocks", [])) or page.get("text", "")
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    questions = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for name in names:
        answer_ops.validate = validate_best_page if name in ("h2b", "h2b-rep") else _orig_validate
        cfg = variant(name, content)
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version} | 후처리 {[x.op for x in cfg.post]} | 검색 {[r.op for r in cfg.retrieval[0].retrievers]}", flush=True)
        run(name, cfg, built.index_version, questions)
    if "h3" in names:
        n = sum(1 for v in DECOMP.values() if v["subs"])
        print(f"[h3] 나눈 질문 {n}개 / {len(DECOMP)}", flush=True)


if __name__ == "__main__":
    main()
