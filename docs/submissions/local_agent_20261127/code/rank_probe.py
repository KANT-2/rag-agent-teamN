"""필수 근거의 후보 순위 확인 (11/25, 로컬 전용, LLM 호출 없음 — 질문 임베딩만).
A 설정 검색(벡터 30 + BM25 30 → RRF)을 그대로 돌리되 합친 목록을 50위까지 본다. 용어 사전을 넣은 질문도 함께 본다.
필수 근거 = (문서, 쪽 범위, 본문에 꼭 있어야 할 말). 평가 질문 원문은 출력하지 않는다.
"""
import json
import sys

import gen_gloss
import gen_mix
import gen_mix4
from gen_mix import CMP, KEY, WORK

from app.observability.tracer import Tracer
from app.pipeline.index_store import load_index
from app.pipeline.online import retrieve

NEED = {  # 문항 → [(이름, 문서 앞글자, 쪽 범위, 꼭 있어야 할 말)]
    "D009": [("모델1 수동 급지 슬롯 1매", "MAN-INKJET", range(44, 47), "수동 급지 슬롯"),
             ("모델2 다용도 용지함 80매", "MAN-INKJET", range(1, 467), "80매")],
    "D014": [("첫 복사 10초", "MAN-LASER", range(625, 628), "첫 복사"),
             ("첫장 인쇄 8.5초", "MAN-LASER", range(625, 629), "8.5초")],
    "D023": [("ADF 양면 팩스", "MAN-LASER", range(1, 634), "양면 팩스"),
             ("ADF 최대 50매", "MAN-LASER", range(50, 54), "50매")],
    "D025": [("인쇄 470 W", "MAN-LASER", range(622, 623), "470 W"),
             ("복사 490 W", "MAN-LASER", range(622, 624), "490 W")],
    "D004": [("USB 고속 2.0", "MAN-INKJET", range(455, 463), "고속 USB 2.0")],
}


def ranks(lst, doc, pages, key):
    for i, h in enumerate(lst, start=1):
        pg = h.pdf_pages or [h.pdf_page]
        if h.document_id.startswith(doc) and any(p in pages for p in pg) and key in h.text:
            return i
    return None


def main() -> None:
    content = gen_mix4.content_with_guides()
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    gold = {json.loads(x)["id"]: json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()}
    for label, name in (("원래 질문", "a"), ("용어 사전", "gl")):
        cfg = gen_gloss.variant(name, content)
        d = cfg.model_dump(mode="json")
        d["retrieval"][0]["top_k"] = 50
        for r in d["retrieval"][0]["retrievers"]:
            r["params"]["top_k"] = 30
        cfg = type(cfg).model_validate(d)
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        idx = load_index(built.index_version)
        print(f"===== {label}", flush=True)
        for q, needs in NEED.items():
            res, extra, ctx, _ = retrieve(gold[q]["question"], cfg, idx, Tracer("online"), openai_api_key=KEY)
            dense = next((v for k, v in extra.items() if "dense" in k), [])
            bm25 = next((v for k, v in extra.items() if "bm25" in k), [])
            cells = []
            for nm, doc, pages, key in needs:
                cells.append(f"{nm}: 합침 {ranks(res, doc, pages, key)} · 벡터 {ranks(dense, doc, pages, key)} · BM25 {ranks(bm25, doc, pages, key)}")
            print(f"{q} {gold[q]['qtype']} | " + " | ".join(cells), flush=True)


if __name__ == "__main__":
    sys.argv = sys.argv[:1]
    main()
