"""H5 쪽을 넘는 표의 머리글·값 연결 (11/25, 로컬 전용). 검색은 고정하고 AI 에 넘기는 문맥 글만 바꾼다.
대상: 사양 표가 앞 쪽에서 이어지는 쪽 (레이저 623~629, 잉크젯 457~460·462·463).
그 쪽의 조각이 문맥에 들어가면, 앞 쪽 마지막 줄 몇 개(행 이름·모델 조건)를 '[앞 쪽 표에서 이어짐]' 으로 앞에 붙인다.
쪽 출처(근거 쪽)는 그대로 — 붙인 글은 이어짐을 알려 주는 머리글일 뿐.
근거: TableRAG (NeurIPS 2024) 필요한 표 정보만 골라 연결, Tables as Texts or Images (ACL Findings 2024) 표 표현이 답에 영향.
기준선 = A + 빈 조각 정리 (base-1/2 와 짝 비교). h5-1/2 : 생성 캐시 끔.
"""
import json
import re
import sys

import gen_gloss
import gen_junk
import gen_mix
import gen_mix4
from gen_mix import CMP, KEY, WORK

import pymupdf
from pydantic import BaseModel, Field

from app.operators import operator

RAW = r"C:\dev\rag-agent-teamN\submission\data\raw"
CONT = {"MAN-LASER-CVL2508": set(range(623, 629)), "MAN-INKJET-CVT830": {457, 458, 459, 460, 462, 463}}  # 629(OS 표)는 머리글이 쪼개져 뺌
_PREV: dict[tuple[str, int], str] = {}
STATS = {"prepended": 0}


def prev_tail(doc: str, page: int, n: int) -> str:
    key = (doc, page)
    if key not in _PREV:
        with pymupdf.open(f"{RAW}\\{doc}.pdf") as d:
            lines = [l.strip() for l in d[page - 2].get_text().splitlines() if l.strip()]
        lines = [l for l in lines if not re.fullmatch(r"\d{1,4}", l)]  # 쪽번호 줄 빼기
        # 뒤에서부터 마지막 '행 이름' 줄(짧은 한글 줄, 예: '복사 2', '인쇄', '(저소음 모드) 2')까지 거슬러 올라간다 (최대 n줄)
        label = re.compile(r"^[가-힣][가-힣\s()·/]{0,18}(\s?\d)?$")
        start = max(0, len(lines) - n)
        for i in range(len(lines) - 1, max(-1, len(lines) - n - 1), -1):
            if label.match(lines[i]):
                start = i
                break
        _PREV[key] = " / ".join(lines[start:])
    return _PREV[key]


class H5Params(BaseModel):
    lines: int = Field(14)


@operator("post", "spec_prev_label", "앞 쪽 표 머리글 붙이기 (시험용)", H5Params,
          "사양 표가 이어지는 쪽의 조각에 앞 쪽 마지막 줄을 머리글로 붙인다 (검색 순위·쪽 출처는 그대로)", result_level="mixed")
def spec_prev_label(hits, p: H5Params, ctx):
    out = []
    for h in hits:
        doc = h.document_id
        pages = h.pdf_pages or [h.pdf_page]
        first = min(pages)
        if doc in CONT and first in CONT[doc]:
            tail = prev_tail(doc, first, p.lines)
            out.append(h.model_copy(update={"text": f"[앞 쪽({first - 1}쪽) 표에서 이어짐: … {tail}]\n" + h.text}))
            STATS["prepended"] += 1
        else:
            out.append(h)
    return out


def main() -> None:
    names = sys.argv[1:] or ["h5-1", "h5-2"]
    content = gen_junk.content_fixed()
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    questions = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for name in names:
        STATS["prepended"] = 0
        cfg = gen_gloss.variant("a", content)
        d = cfg.model_dump(mode="json")
        d["post"] = [{"op": "spec_prev_label", "params": {"lines": 14}}]
        d["cache"]["llm_generation"] = "bypass"
        cfg = type(cfg).model_validate(d)
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version}", flush=True)
        gen_gloss.run(name, cfg, built.index_version, questions, CMP / "private_day1" / f"gen_lab-{name}-day1.jsonl")
        print(f"[{name}] 머리글 붙인 문맥 {STATS['prepended']}개", flush=True)


if __name__ == "__main__":
    main()
