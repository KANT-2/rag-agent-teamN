"""브로슈어 2종 파싱 (11/26, Day-5 준비). 사양표 쪽은 글자 좌표로 행·열을 다시 맞춰 '모델 · 항목: 값' 줄로 바꾸고,
나머지 쪽은 쪽 글 그대로. 대상 10종이 아닌 모델의 열은 값으로 쓰지 않는다(표 머리에 '같은 표에 있는 대상 밖 모델' 표시만 남김).
여러 열에 걸친 값(병합 셀)은 겹치는 대상 모델 열 모두에 붙인다. 각주 표시((i) 등)는 남기고, 같은 쪽 각주 글을 표 끝에 붙인다.
출력: lab_input/bro_pages.json (랩 '직접 입력' 쪽 형식: source_file, pdf_page, blocks[{text}], section_path) + 확인용 bro_preview.txt
"""
import json
import re
import sys
from pathlib import Path

import pymupdf

SRC = Path(r"C:\dev\brother-pdfs-v3")
TARGETS = ["DCP-T530DW", "DCP-T730DW", "DCP-T830DW", "DCP-T835DW", "MFC-T930DW",
           "HL-L2464DW", "DCP-L2605DW", "DCP-L2640DW", "MFC-L2805DW", "MFC-L2885DW"]
SPEC_PAGES = {"BRO-INKJET-T830": {6, 7}, "BRO-LASER-L2805": {5}}
MODEL_RE = re.compile(r"^(?:DCP|MFC|HL)-[A-Z]?\d{3,4}[A-Z]*(?:/(?:DCP|MFC|HL)-[A-Z]?\d{3,4}[A-Z]*)*$")


def _lines(ws, tol=4):
    """글자 가운데 높이로 줄을 묶고(큰 글씨 숫자도 같은 줄), 줄 안에서는 왼쪽부터."""
    out = []
    for w in sorted(ws, key=lambda w: (w[1] + w[3]) / 2):
        cy = (w[1] + w[3]) / 2
        if out and abs(cy - out[-1][0]) <= tol:
            out[-1][1].append(w)
        else:
            out.append([cy, [w]])
    return [sorted(l[1], key=lambda w: w[0]) for l in out]


def spec_lines(page):
    """행 = 가로 테두리선 사이 띠, 열 = 머리글 모델 이름 위치.
    병합 칸 = 그 띠의 아래 테두리선 하나가 여러 열 가운데를 덮는 경우 → 그 열 모두에 같은 값."""
    drs = page.get_drawings()
    hseg = [((d["rect"].y0 + d["rect"].y1) / 2, d["rect"].x0, d["rect"].x1) for d in drs
            if d["rect"].height < 1.5 and d["rect"].width > 15]
    vseg = [((d["rect"].x0 + d["rect"].x1) / 2, d["rect"].y0, d["rect"].y1) for d in drs
            if d["rect"].width < 1.5 and d["rect"].height > 3]
    ys = []
    for y in sorted(round(h[0], 1) for h in hseg):
        if not ys or y - ys[-1] > 1.5:
            ys.append(y)
    words = page.get_text("words")
    heads = [w for w in words if MODEL_RE.match(w[4])]
    if len(heads) < 2:
        return None
    top = min(w[1] for w in heads)
    hw = sorted([w for w in heads if abs(w[1] - top) < 4], key=lambda w: w[0])
    centers = [(w[0] + w[2]) / 2 for w in hw]
    step = (centers[-1] - centers[0]) / (len(centers) - 1)
    cols = [{"name": w[4], "c": c, "x0": c - step / 2, "x1": c + step / 2} for w, c in zip(hw, centers)]
    label_x = cols[0]["x0"]
    head_bot = max(w[3] for w in hw)
    targets = [c for c in cols if any(t in c["name"].split("/") for t in TARGETS)]
    others = [c["name"] for c in cols if c not in targets]
    out, label = [], ""
    for t, b in zip(ys, ys[1:]):
        if b <= head_bot + 1:
            continue
        band = [w for w in words if t < (w[1] + w[3]) / 2 < b]
        if not band:
            continue
        labw = [w for w in band if w[2] <= label_x + 3]
        if labw:
            label = " ".join(" ".join(w[4] for w in ln) for ln in _lines(labw))
        merged = []  # 아래 테두리선 하나가 덮는 열 묶음
        for y, x0, x1 in hseg:
            if abs(y - b) <= 1.5:
                grp = [c["name"] for c in cols if x0 - 1 <= c["c"] <= x1 + 1]
                if len(grp) >= 2:
                    merged.append(set(grp))
        per = {c["name"]: [] for c in cols}
        for ln in _lines([w for w in band if w[2] > label_x + 3]):
            segs, cur = [], None
            for w in ln:
                if cur and w[0] - cur["x1"] < 9:
                    cur["x1"] = w[2]; cur["t"].append(w[4])
                else:
                    cur = {"x0": w[0], "x1": w[2], "t": [w[4]]}; segs.append(cur)
            for sg in segs:
                mid = (sg["x0"] + sg["x1"]) / 2
                hit = {c["name"] for c in cols if sg["x0"] - 2 <= c["c"] <= sg["x1"] + 2} or {c["name"] for c in cols if c["x0"] <= mid < c["x1"]}
                # 11/27 수정: 두 열에 걸친 병합 칸을 가운데 정렬한 값은 열 경계 바로 옆에 놓인다(예: 레이저 소모품 '1,200 페이지'가
                # 경계에서 몇 px 옆이라 대상 밖 열로 가서 버려짐) → 경계에서 열 간격의 12% 안이면 양쪽 열 모두에 붙인다.
                for a, b2 in zip(cols, cols[1:]):
                    if abs(mid - (a["c"] + b2["c"]) / 2) < step * 0.12:
                        hit |= {a["name"], b2["name"]}
                for grp in merged:
                    if hit & grp:
                        hit |= grp
                for n in hit:
                    if " ".join(sg["t"]) not in per[n]:
                        per[n].append(" ".join(sg["t"]))
        # 대상 칸이 비었고 옆 칸과 사이에 세로 칸막이선이 없으면 병합 칸 → 옆 칸 값을 같이 쓴다 (칸막이가 있으면 안 붙임)
        def divider(i, j):
            bx = (cols[i]["c"] + cols[j]["c"]) / 2
            return any(abs(x - bx) < step * 0.35 and y0 < b - 1 and y1 > t + 1 for x, y0, y1 in vseg)
        for c in targets:
            i = cols.index(c)
            if per[c["name"]]:
                continue
            for d in (-1, 1):
                j = i
                while 0 <= j + d < len(cols) and not divider(min(j, j + d), max(j, j + d)):
                    j += d
                    if per[cols[j]["name"]]:
                        per[c["name"]] = list(per[cols[j]["name"]])
                        break
                if per[c["name"]]:
                    break
        for c in targets:
            val = " ".join(per[c["name"]])
            if val and val != c["name"]:
                out.append((c["name"], label, val))
    foot = [w for w in words if (w[1] + w[3]) / 2 > (ys[-1] if ys else 0) + 1]
    notes = [" ".join(w[4] for w in ln) for ln in _lines(foot)]
    return {"targets": [c["name"] for c in targets], "others": others, "rows": out, "notes": notes}


def page_text(page):
    return re.sub(r"[ \t]+\n", "\n", page.get_text()).strip()


def footnotes(text):
    return [l.strip() for l in text.splitlines() if re.match(r"^\(?(?:i{1,3}|iv|v|vi{0,3}|ix|x)\)?\s+\S", l.strip()) or l.strip().startswith(("*", "#", "^"))]


def main() -> None:
    pages, preview = [], []
    for doc in ("BRO-INKJET-T830", "BRO-LASER-L2805"):
        d = pymupdf.open(SRC / f"{doc}.pdf")
        for i, pg in enumerate(d, 1):
            raw = page_text(pg)
            sp = spec_lines(pg) if i in SPEC_PAGES[doc] else None
            if sp and sp["rows"]:
                head = f"[{doc} 제품 사양표] 대상 모델 열: {', '.join(sp['targets'])}"
                if sp["others"]:
                    head += f" (같은 표의 대상 밖 모델 {', '.join(sp['others'])} 값은 뺐음)"
                body = "\n".join(f"{m} · {lab}: {val}" for m, lab, val in sp["rows"])
                notes = sp.get("notes") or footnotes(raw)
                text = head + "\n" + body + ("\n[표 각주] " + " / ".join(notes) if notes else "")
                section = [f"{doc} 제품 사양"]
            else:
                text = raw
                section = [f"{doc} 제품 소개"]
            pages.append({"source_file": f"{doc}.pdf", "pdf_page": i, "section_path": section if text else ["(색인 제외)"],
                          "blocks": [{"text": text}] if text else []})
            preview.append(f"===== {doc} p{i} ({section[0]}, {len(text)}자)\n{text}\n")
    out = Path(__file__).resolve().parent / "lab_input"
    (out / "bro_pages.json").write_text(json.dumps({"pages": pages}, ensure_ascii=False), encoding="utf-8")
    (out / "bro_preview.txt").write_text("\n".join(preview), encoding="utf-8")
    print("쪽", len(pages), "| 사양표 줄", sum(p["blocks"][0]["text"].count("\n") for p in pages if p["section_path"][0].endswith("사양")))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
