"""Brother 공통 설명서 PDF → 조각(chunk) 목록.

설명서 구조 (2026-11-20 확인):
- 주제(topic)는 항상 새 쪽에서 시작하고, 첫 줄에 "Home > ..." 경로, 그 아래 큰 제목(14.5pt)이 있다.
- 제목 아래 "관련 모델: A/B/C" 줄이 있으면 그 주제는 그 모델에만 해당한다. 없으면 설명서의 모든 모델에 해당.
- 소제목(12.5pt)이 모델 이름 목록인 경우가 있다 (예: "MFC-L2800DW/MFC-L2805DW") → 그 아래 내용은 그 모델 전용.
- 쪽 맨 아래 숫자는 인쇄된 쪽번호. Runner 에는 PDF 파일 기준 쪽번호(1부터)를 보낸다.
- "관련 정보" 이후는 다른 주제로 가는 링크 목록이라 버린다.

조각은 (주제, 소제목, 쪽) 단위로 만들고 길면 문단 단위로 나눈다. 그래서 조각 하나는 항상 한 쪽에만 속한다.
"""

import re
from dataclasses import dataclass, field

import pymupdf

from ..config import TARGET_MODELS

DOC_LABELS = {"MAN-INKJET-CVT830": "잉크젯 공통 설명서", "MAN-LASER-CVL2508": "흑백 레이저 공통 설명서"}

MAX_CHARS = 900  # 조각 하나의 본문 최대 길이 (대략)
MIN_CHARS = 25  # 이보다 짧은 본문은 버린다 (그림만 있는 쪽 등)
TAIL_MERGE_CHARS = 150  # 같은 쪽·같은 소절의 이보다 짧은 꼬리는 앞 조각에 붙인다
CARRY_CHARS = 220  # 다음 조각 앞에 겹쳐 넣을 앞 조각 끝부분 길이

_JUNK = re.compile(r"[一-鿿-]")  # 그림 속 아이콘 글꼴에서 나오는 깨진 한자·사용자 정의 문자
_HANGUL = re.compile(r"[가-힣]")
_CODE = re.compile(r"(?<![A-Za-z0-9])(?:DCP|MFC|HL)-[A-Z]?\d{3,4}[A-Z]*(?![A-Za-z0-9])")
_MODEL_HEADING = re.compile(r"^[\sA-Z0-9\-/,]+$")
_ITEM_START = re.compile(r"^(•|>>|\d+\.|[a-z]\.|[①-⑳])")


@dataclass
class Row:
    y: float
    size: float
    text: str


@dataclass
class Para:
    y_last: float
    size: float
    text: str


@dataclass
class Chunk:
    chunk_id: str
    document_id: str
    pdf_page: int
    printed_page: str | None
    section: str  # "Home >" 경로 (Home 제외)
    title: str
    subheading: str | None
    applicable_models: list[str]  # 대상 10종 중 이 조각이 해당하는 모델
    model_restricted: bool  # "관련 모델" 또는 모델 소제목으로 범위가 좁혀졌는지
    related_models_raw: list[str]  # "관련 모델:" 줄에 적힌 모델 전부 (형제 모델 포함)
    text: str
    header: str = ""
    extra: dict = field(default_factory=dict)


def _page_rows(page) -> tuple[list[Row], str | None, str | None]:
    """쪽 하나 → (본문 줄, Home 경로, 인쇄 쪽번호). 같은 높이에 있는 조각들은 한 줄로 합친다."""
    d = page.get_text("dict", sort=True)
    raw = []
    for b in d["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b["lines"]:
            text = _JUNK.sub("", "".join(s["text"] for s in ln["spans"])).strip()
            if text:
                raw.append((ln["bbox"][1], ln["bbox"][0], max(s["size"] for s in ln["spans"]), text))
    raw.sort(key=lambda r: (round(r[0]), r[1]))

    rows: list[Row] = []
    for y, _x, size, text in raw:
        if rows and abs(rows[-1].y - y) <= 2.5:
            rows[-1].text += " " + text
            rows[-1].size = max(rows[-1].size, size)
        else:
            rows.append(Row(y, size, text))

    crumb = printed = None
    body = []
    for r in rows:
        if r.y > 795 and (r.text.isdigit() or set(r.text) <= set("ivxlc")):
            printed = r.text
        elif r.y > 795 and r.text.startswith("버전"):
            continue
        elif r.y < 80 and r.text.startswith("Home >"):
            crumb = r.text
        else:
            body.append(r)
    return body, crumb, printed


def _join(a: str, b: str) -> str:
    # 한국어는 줄바꿈이 낱말 중간에서도 일어나서, 한글끼리 이어질 때는 띄어쓰기 없이 붙인다.
    if a.endswith("/") or (a and b and _HANGUL.match(a[-1]) and _HANGUL.match(b[0])):
        return a + b
    return a + " " + b


def _paragraphs(rows: list[Row]) -> list[Para]:
    paras: list[Para] = []
    for r in rows:
        prev = paras[-1] if paras else None
        continues = (
            prev is not None
            and r.size < 11.8
            and prev.size < 11.8
            and 0 < r.y - prev.y_last <= 13.5
            and not _ITEM_START.match(r.text)
        )
        # 모델 소제목이 두 줄로 넘어간 경우 (예: "DCP-T530DW/…/DCP-T735DW/" + "DCP-T830DW/DCP-T835DW")
        # 한 줄로 합친다. 안 합치면 둘째 줄만 소제목이 되어 첫 줄 모델(대상 3종)이 빠진다. (11/23 원문 대조로 발견)
        heading_wrap = (
            prev is not None
            and 12.2 <= r.size < 13.8
            and 12.2 <= prev.size < 13.8
            and prev.text.rstrip().endswith("/")
            and 0 < r.y - prev.y_last <= 20
        )
        if heading_wrap:
            prev.text = prev.text.rstrip() + r.text.strip()
            prev.y_last = r.y
            continue
        if continues:
            prev.text = _join(prev.text, r.text)
            prev.y_last = r.y
        else:
            paras.append(Para(r.y, r.size, r.text))
    return paras


def _codes(text: str) -> list[str]:
    out: list[str] = []
    for c in _CODE.findall(text.replace(" ", "")):
        if c not in out:
            out.append(c)
    return out


def chunk_document(pdf_path: str, document_id: str) -> list[Chunk]:
    doc_targets = [m for m, d in TARGET_MODELS.items() if d == document_id]
    doc = pymupdf.open(pdf_path)

    # 1) 쪽들을 주제 단위로 묶는다
    topics: list[dict] = []
    for i in range(doc.page_count):
        body, crumb, printed = _page_rows(doc[i])
        if crumb:
            topics.append({"crumb": crumb, "pages": []})
        if topics:
            topics[-1]["pages"].append((i + 1, printed, _paragraphs(body)))

    chunks: list[Chunk] = []
    page_counter: dict[int, int] = {}

    for topic in topics:
        section = re.sub(r"\s*>\s*", " > ", topic["crumb"].removeprefix("Home >").strip())
        first_paras = topic["pages"][0][2]
        title = next((p.text for p in first_paras if p.size >= 13.8), section.split(" > ")[-1])
        if title == "목차" or section.endswith("목차"):
            continue

        # 2) 관련 모델
        related_raw: list[str] = []
        for p in first_paras[:4]:
            if p.text.startswith("관련 모델"):
                related_raw = _codes(p.text)
                p.text = ""  # 본문에서는 빼고 머리말에 넣는다
                break
        restricted = bool(related_raw)
        topic_models = [m for m in doc_targets if m in related_raw] if restricted else list(doc_targets)
        if not topic_models:
            continue  # 범위 밖 형제 모델 전용 주제

        # 3) 소제목·쪽 단위로 본문을 모아 조각을 만든다.
        #    표가 쪽 경계·길이 제한에서 끊기면 "모델 조건"과 "값"이 갈라지므로,
        #    앞 조각의 마지막 문단(carry)을 다음 조각 앞에 겹쳐 넣고, 너무 짧은 꼬리는 앞 조각에 붙인다.
        st = {"sub": None, "models": topic_models, "restricted": restricted, "carry": []}

        def flush(new: list[str], pdf_page: int, printed: str | None) -> None:
            new_text = "\n".join(new).strip()
            if not new_text:
                return
            prev = chunks[-1] if chunks else None
            same_place = (
                prev is not None
                and prev.document_id == document_id
                and prev.pdf_page == pdf_page
                and prev.title == title
                and prev.subheading == st["sub"]
            )
            if same_place and len(new_text) < TAIL_MERGE_CHARS:
                prev.text += "\n" + new_text
            else:
                text = "\n".join(st["carry"] + new).strip()
                if len(new_text) >= MIN_CHARS:
                    n = page_counter.get(pdf_page, 0) + 1
                    page_counter[pdf_page] = n
                    chunks.append(
                        Chunk(
                            chunk_id=f"{document_id}#p{pdf_page}#{n:02d}",
                            document_id=document_id,
                            pdf_page=pdf_page,
                            printed_page=printed,
                            section=section,
                            title=title,
                            subheading=st["sub"],
                            applicable_models=list(st["models"]),
                            model_restricted=st["restricted"],
                            related_models_raw=related_raw,
                            text=text,
                        )
                    )
            # 다음 조각에 겹쳐 넣을 마지막 문단 (최대 2개, 220자 이내)
            carry: list[str] = []
            for t in reversed(new):
                if len(carry) == 2 or sum(map(len, carry)) + len(t) > CARRY_CHARS:
                    break
                carry.insert(0, t)
            st["carry"] = carry

        stop = False
        for pdf_page, printed, paras in topic["pages"]:
            if stop:
                break
            new: list[str] = []
            size = sum(map(len, st["carry"]))
            for p in paras:
                t = p.text.strip()
                if not t or t == title and p.size >= 13.8:
                    continue
                if t == "관련 정보":
                    stop = True
                    break
                if t.startswith(">> "):
                    continue  # 쪽 안 이동 링크 (아래 소제목과 같음)
                if 12.2 <= p.size < 13.8:  # 소제목
                    flush(new, pdf_page, printed)
                    new, st["carry"], size = [], [], 0
                    st["sub"] = t
                    if _MODEL_HEADING.match(t) and _codes(t):
                        heading_codes = _codes(t)
                        st["models"] = [m for m in topic_models if m in heading_codes]
                        st["restricted"] = True
                    else:
                        st["models"], st["restricted"] = topic_models, restricted
                    continue
                if not st["models"]:
                    continue  # 범위 밖 모델 전용 소절
                if size + len(t) > MAX_CHARS and new:
                    flush(new, pdf_page, printed)
                    new, size = [], sum(map(len, st["carry"]))
                new.append(t)
                size += len(t) + 1
            flush(new, pdf_page, printed)

    for c in chunks:
        c.header = make_header(c)
    return chunks


def make_header(c: Chunk) -> str:
    place = f"{c.section}" + (f" > {c.subheading}" if c.subheading and c.subheading != c.title else "")
    models = ", ".join(c.applicable_models)
    scope = "" if c.model_restricted else " (이 설명서의 모든 대상 모델 공통)"
    return f"[{DOC_LABELS[c.document_id]}] {place}\n[제목] {c.title}\n[적용 모델] {models}{scope}"
