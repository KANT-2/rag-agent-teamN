"""Day-5용 v3 자료(기존 4종 + 브로슈어 2종) 설정. 우승 설정(rb4: 900자 + 모델명 색인 + bge-m3 재정렬, 문맥 4)과 모든 단계가 같고
입력 JSON 에 브로슈어 쪽만 더한다. 오늘(Day-4) 제출 설정은 바꾸지 않는다.
"""
import json
import re
from pathlib import Path

import gen_h5json
import gen_mix4
import rerank_probe
from gen_mix import CMP, WORK

BRO_DIR = Path(r"C:\dev\brother-pdfs-v3")
BRO_MODELS = {"BRO-INKJET-T830": ["DCP-T730DW", "DCP-T830DW", "MFC-T930DW"], "BRO-LASER-L2805": ["MFC-L2805DW"]}
TARGETS = ["DCP-T530DW", "DCP-T730DW", "DCP-T830DW", "DCP-T835DW", "MFC-T930DW",
           "HL-L2464DW", "DCP-L2605DW", "DCP-L2640DW", "MFC-L2805DW", "MFC-L2885DW"]


def bro_pages() -> list[dict]:
    src = json.loads((CMP / "lab_input" / "bro_pages.json").read_text(encoding="utf-8"))["pages"]
    out = []
    for p in src:
        doc = p["source_file"][:-4]
        if not p["blocks"]:
            out.append({"source_file": p["source_file"], "pdf_page": p["pdf_page"], "text": "(색인 제외)", "section_path": ["(색인 제외)"]})
            continue
        text = p["blocks"][0]["text"]
        if p["section_path"][0].endswith("사양"):
            m = re.search(r"대상 모델 열: ([^(\n]+)", text)
            models = [t for t in TARGETS if m and t in m.group(1)]
        else:
            models = [t for t in TARGETS if t in text] or BRO_MODELS[doc]
        out.append({"source_file": p["source_file"], "pdf_page": p["pdf_page"], "section_path": p["section_path"],
                    "blocks": [{"kind": "paragraph", "text": text, "applicable_models": models, "section_path": p["section_path"]}]})
    return out


def content_v3() -> str:
    pages = json.loads(gen_h5json.content_h5())["pages"] + bro_pages()
    return json.dumps({"pages": pages}, ensure_ascii=False)


def cfg_v3(bypass: bool = False):
    cfg = rerank_probe.cfg_for(900, 4, rerank_probe.MODELS["bge-m3"], bypass=bypass, models_idx=True)
    d = cfg.model_dump(mode="json")
    d["parse"]["params"]["content"] = content_v3()
    return type(cfg).model_validate(d)


def pdfs_v3() -> list[Path]:
    return (sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
            + sorted(BRO_DIR.glob("BRO-*.pdf")))
