"""가설 N3 (11/26, 로컬 전용): 사양 표 행의 각주 번호에 같은 쪽 원문의 각주 글을 붙여 '값·조건'을 한 읽기 단위로.
검색·재정렬·최종 4개·프롬프트는 그대로(재정렬 뒤 post 단계라 순위 안 바뀜), 문맥 글만 바뀐다. 쪽 출처 그대로.
대상: 사양 부록 쪽(레이저 615~633, 잉크젯 452~466). 각주 정의는 원문 PDF 쪽 줄에서 'N' 한 줄 + 다음 줄, 또는 'N 글' 꼴.
번호가 쪽 안에서 표마다 다시 시작하므로, 표 행 위치 다음에 처음 나오는 같은 번호의 각주를 쓴다. 못 찾으면 그대로 둔다.
사용: python n3_footnote.py --probe | n3-1 n3-2 (개발 세트) | n3p-1 n3p-2 (연습 41)
"""
import json
import re
import sys

import gen_gloss
import gen_mix
import gen_mix4
import retr_sweep
from gen_mix import CMP, KEY, WORK
from n1_probe import variant

import pymupdf
from pydantic import BaseModel

from app.operators import operator

RAW = r"C:\dev\rag-agent-teamN\submission\data\raw"
SPEC = {"MAN-LASER-CVL2508": range(615, 634), "MAN-INKJET-CVT830": range(452, 467)}
_LINES: dict = {}
STATS = {"chunks": 0, "notes": 0}
MARK = re.compile(r"(?<=[^.\s\d] )([1-9])(?= |$)")


def page_lines(doc: str, page: int) -> list[str]:
    if (doc, page) not in _LINES:
        with pymupdf.open(f"{RAW}\\{doc}.pdf") as d:
            _LINES[(doc, page)] = [l.strip() for l in d[page - 1].get_text().splitlines() if l.strip()]
    return _LINES[(doc, page)]


def defs_after(lines: list[str], start: int) -> dict[str, str]:
    """start 줄 뒤에서 처음 나오는 각주 번호별 글."""
    out = {}
    for i in range(start, len(lines)):
        l = lines[i]
        if re.fullmatch(r"[1-9]", l) and i + 1 < len(lines) and not re.match(r"^[\d•(]", lines[i + 1]):
            out.setdefault(l, lines[i + 1])
        else:
            for m in re.finditer(r"(?:^|(?<=\. ))([1-9]) ([^\d\s].*?)(?=\s[1-9] [^\d\s]|$)", l):
                if m.group(2).endswith((".", "다.", ")")) or "표준" in m.group(2):
                    out.setdefault(m.group(1), m.group(2).strip())
    return out


def annotate(text: str, doc: str, pages: list[int]) -> tuple[str, int]:
    spec_pages = [p for p in pages if p in SPEC.get(doc, ())]
    if not spec_pages:
        return text, 0
    lines = [l for p in spec_pages for l in page_lines(doc, p)]
    out, n = [], 0
    for line in text.split("\n"):
        new = line
        for m in reversed(list(MARK.finditer(line))):
            label = line[:m.start()].strip()[-8:]
            idx = next((i for i, l in enumerate(lines) if label and label in l), None)
            if idx is None:
                continue
            note = defs_after(lines, idx + 1).get(m.group(1))
            if note and note not in line:
                new = new[:m.end()] + f"[각주{m.group(1)}: {note}]" + new[m.end():]
                n += 1
        out.append(new)
    return "\n".join(out), n


class Params(BaseModel):
    pass


@operator("post", "spec_footnote", "사양 표 각주 붙이기 (시험용)", Params,
          "사양 쪽 표 행의 각주 번호 뒤에 같은 쪽 원문의 각주 글을 붙인다 (순위·쪽 출처 그대로)", result_level="mixed")
def spec_footnote(hits, p: Params, ctx):
    out = []
    for h in hits:
        text, n = annotate(h.text, h.document_id, h.pdf_pages or [h.pdf_page])
        if n:
            STATS["chunks"] += 1
            STATS["notes"] += n
            out.append(h.model_copy(update={"text": text}))
        else:
            out.append(h)
    return out


def cfg_n3(bypass: bool):
    c = variant(30, True)
    d = c.model_dump(mode="json")
    d["post"] = list(d["post"]) + [{"op": "spec_footnote", "params": {}}]
    if bypass:
        d["cache"]["llm_generation"] = "bypass"
    return type(c).model_validate(d)


def main() -> None:
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    split = json.loads((CMP / "submission" / "eval" / "practice_v3_SPLIT.json").read_text(encoding="utf-8"))
    hold = set(split["보류(holdout)"])
    day1 = retr_sweep.load(CMP / "private_day1" / "day1_dev.jsonl")
    prac = [q for q in retr_sweep.load(CMP / "submission" / "eval" / "practice_v3.jsonl") if q["id"] not in hold]
    if "--probe" not in sys.argv:  # 연습 세트는 문맥 글이 바뀌는 7문항만 생성 (나머지는 글이 같아 영향 없음)
        prac = [q for q in prac if q["id"] in {"P002", "P006", "P008", "P009", "P013", "P027", "P030"}]
    if "--probe" in sys.argv:
        from app.observability.tracer import Tracer
        from app.pipeline.index_store import load_index
        from app.pipeline.online import assemble_context, retrieve
        ca, cb = variant(30, True), cfg_n3(False)
        idx = load_index(gen_mix.build_index(ca, "compare", pdfs=pdfs, openai_api_key=KEY).index_version)
        for sname, qs in (("개발", day1), ("연습", prac)):
            changed, same4, add = [], 0, 0
            for q in qs:
                ra, _, xa, _ = retrieve(q["question"], ca, idx, Tracer("online"), openai_api_key=KEY)
                rb, _, xb, _ = retrieve(q["question"], cb, idx, Tracer("online"), openai_api_key=KEY)
                xa.cfg, xb.cfg = ca, cb
                fa, _ = assemble_context(xa, ra, None)
                fb, _ = assemble_context(xb, rb, None)
                same4 += [r.chunk_id for r in fa] == [r.chunk_id for r in fb]
                da = sum(len(r.text) for r in fa); db = sum(len(r.text) for r in fb)
                if db != da:
                    changed.append(q["id"]); add += db - da
                if q["id"] in ("D004", "D014"):
                    for r in fb:
                        for l in r.text.split("\n"):
                            if "[각주" in l:
                                print(f"   {q['id']} p{r.pdf_pages}: {l[:220]}")
            print(f"[{sname}] 문맥 글이 바뀐 문항 {len(changed)}개 {changed} | 최종 4개 같음 {same4}/{len(qs)} | 늘어난 글자 합 {add} (문항당 평균 {add / max(1, len(changed)):.0f}자)", flush=True)
        return
    for name in sys.argv[1:]:
        is_prac = name.startswith("n3p")
        cfg = cfg_n3(True)
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        out = CMP / f"gen_lab-{name}.jsonl" if is_prac else CMP / "private_day1" / f"gen_lab-{name}-day1.jsonl"
        STATS.update(chunks=0, notes=0)
        gen_gloss.run(name, cfg, built.index_version, prac if is_prac else day1, out)
        print(f"[{name}] 각주 붙인 조각 {STATS['chunks']} · 각주 {STATS['notes']}", flush=True)


if __name__ == "__main__":
    main()
