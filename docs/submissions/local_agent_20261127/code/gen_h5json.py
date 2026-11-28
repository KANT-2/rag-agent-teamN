"""H5 JSON 판 (11/25, 로컬 전용) — 랩 화면(직접 입력 JSON)만으로 옮길 수 있는 형태.
빈 조각 정리 JSON 에서, 사양 표가 앞 쪽에서 이어지는 12쪽의 첫 블록 앞에 '[앞 쪽(N쪽) 표에서 이어짐: … 행 이름~끝]' 을 넣는다.
문맥 후처리 판(gen_h5)과 달리 이 글이 색인에도 들어가 검색이 바뀔 수 있다 → 먼저 검색 변화를 보고(--probe), 2회 새로 생성.
"""
import json
import sys

import gen_gloss
import gen_h5
import gen_junk
import gen_mix
import gen_mix4
import rank_probe
from gen_mix import CMP, KEY, WORK

from app.observability.tracer import Tracer
from app.pipeline.index_store import load_index
from app.pipeline.online import retrieve


def content_h5() -> str:
    pages = json.loads(gen_junk.content_fixed())["pages"]
    n = 0
    for p in pages:
        doc = p["source_file"][:-4]
        if doc in gen_h5.CONT and p["pdf_page"] in gen_h5.CONT[doc] and p.get("blocks"):
            tail = gen_h5.prev_tail(doc, p["pdf_page"], 14)
            p["blocks"][0]["text"] = f"[앞 쪽({p['pdf_page'] - 1}쪽) 표에서 이어짐: … {tail}]\n" + p["blocks"][0]["text"]
            n += 1
    print(f"머리글 넣은 쪽 {n}개", flush=True)
    return json.dumps({"pages": pages}, ensure_ascii=False)


def main() -> None:
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    questions = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    base_cfg = gen_gloss.variant("a", gen_junk.content_fixed())
    cfg = gen_gloss.variant("a", content_h5())
    if "--probe" in sys.argv:
        idx_b = load_index(gen_mix.build_index(base_cfg, "compare", pdfs=pdfs, openai_api_key=KEY).index_version)
        idx_h = load_index(gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY).index_version)
        changed, got_b, got_h, tot = [], 0, 0, 0
        for q in questions:
            rb, _, _, _ = retrieve(q["question"], base_cfg, idx_b, Tracer("online"), openai_api_key=KEY)
            rh, _, _, _ = retrieve(q["question"], cfg, idx_h, Tracer("online"), openai_api_key=KEY)
            kb = [(h.document_id, tuple(h.pdf_pages or [h.pdf_page])) for h in rb[:4]]
            kh = [(h.document_id, tuple(h.pdf_pages or [h.pdf_page])) for h in rh[:4]]
            if kb != kh:
                changed.append(q["id"])
            for nm, doc, pages, key in rank_probe.NEED.get(q["id"], []):
                tot += 1
                got_b += bool(rank_probe.ranks(rb[:4], doc, pages, key))
                got_h += bool(rank_probe.ranks(rh[:4], doc, pages, key))
        print(f"문맥 4칸(쪽 기준)이 바뀐 문항 {len(changed)}개: {changed} | 필수 근거 4칸 회수 기준선 {got_b}/{tot} → JSON판 {got_h}/{tot}", flush=True)
        return
    for name in ("h5j-1", "h5j-2"):
        d = cfg.model_dump(mode="json")
        d["cache"]["llm_generation"] = "bypass"
        c = type(cfg).model_validate(d)
        built = gen_mix.build_index(c, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version} 조각 {built.chunk_count}개", flush=True)
        gen_gloss.run(name, c, built.index_version, questions, CMP / "private_day1" / f"gen_lab-{name}-day1.jsonl")


if __name__ == "__main__":
    main()
