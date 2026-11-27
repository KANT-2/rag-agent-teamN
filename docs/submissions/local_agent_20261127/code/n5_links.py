"""N5 연결·이어짐 보강 (11/27, 로컬 전용).
근거(11/26 #62 기록 검토): 여러 단계 질문에서 최종 4개 조각 안의 'uu 관련 정보: <절 제목>' 연결 줄이 가리키는 절, 또는 900자에서
잘린 같은 절의 다음 조각에 답의 나머지가 있었는데 문맥에 없어 '설명서에 나와 있지 않습니다'로 일부만 답함.
동작: 재정렬 뒤 최종 4개(hits[:4])를 정한 다음, ① 각 조각의 바로 다음 조각(같은 문서·같은 절) ② 연결 줄이 가리키는 절의 첫 조각을 후보로 모아
같은 재정렬 모델(bge-reranker-v2-m3)로 질문과의 관련도를 매기고, 기준 이상인 것만 최대 max_add 개를 뒤에 붙인다(토큰 상한).
붙인 조각은 원래 설명서 조각 그대로라 쪽 출처·인용 검증도 그대로다. 문맥 단계는 top_k 를 4 + max_add 로 넓혀야 한다(cfg_n5)."""
import re

from pydantic import BaseModel, Field

from app.operators import operator

LINK = re.compile(r"관련 정보:\s*([^\n•]+?)(?=\s*(?:uu|\n|$))")
STATS = {"q": 0, "added": 0, "cand": 0}
_TITLES: dict = {}


class Params(BaseModel):
    keep: int = Field(4, ge=1, le=10)
    max_add: int = Field(2, ge=0, le=4)
    sibling: bool = Field(False, description="같은 상위 절의 다음 하위 절(다른 모델 묶음)도 후보로. 11/27 짝 비교에서 모델 불일치 거절을 늘려 기본 끔")
    margin: float = Field(0.1, description="붙일 조각의 재정렬 점수가 최종 4번째 조각 점수 - margin 이상일 때만")


MODEL_RE = re.compile(r"[A-Z]{2,4}-[A-Z]{0,2}\d{3,4}[A-Z]{0,4}")


def _models(text):
    return set(MODEL_RE.findall((text or "").upper().replace(" ", "")))


def _other_model(query_models, section_path):
    """질문에 모델명이 있는데, 후보 조각의 절 경로에 모델 묶음(모델명 목록)이 있고 그 안에 질문 모델이 없으면 True.
    11/27 짝 비교: 다른 모델 묶음 조각을 붙이면 '그 모델 정보 없음'으로 거절이 늘었다 (운영진 Q&A: 다른 모델 정보로 답하면 부적절)."""
    if not query_models:
        return False
    groups = [_models(t) for t in (section_path or [])]
    groups = [g for g in groups if g]
    return bool(groups) and not any(query_models & g for g in groups)


LINK_SPAN = 4  # 연결된 절에서 후보로 볼 앞쪽 조각 수 (11/27 진단: 필요한 조각이 절의 첫 조각이 아니라 모델 묶음별 하위 조각이었음)


def _index_titles(idx):
    key = idx.index_version
    if key not in _TITLES:
        by_doc_title, order = {}, {}
        for i, u in enumerate(idx.units):
            order[u.chunk_id] = i
            for t in (u.section_path or []):  # 절 경로의 어느 단계든 그 제목 아래 조각으로 모은다
                lst = by_doc_title.setdefault((u.document_id, t.strip()), [])
                if len(lst) < LINK_SPAN:
                    lst.append(u.chunk_id)
        titles = sorted({t for _, t in by_doc_title if len(t) >= 6}, key=len, reverse=True)
        _TITLES[key] = (by_doc_title, order, titles)
    return _TITLES[key]


def _match(doc, text, by_doc_title, titles):
    t = text.strip()
    if (doc, t) in by_doc_title:
        return by_doc_title[(doc, t)]
    for title in titles:  # 표 칸이 섞여 깨진 연결 글('드럼 카운터 재설정니다') → 안에 든 가장 긴 절 제목
        if title in t and (doc, title) in by_doc_title:
            return by_doc_title[(doc, title)]
    return []


@operator("post", "link_expand", "연결·이어짐 보강 (시험용)", Params,
          "최종 조각의 '관련 정보' 연결 절과 잘린 다음 조각 중 질문과 관련 높은 것을 최대 몇 개 붙인다", result_level="mixed")
def link_expand(hits, p: Params, ctx):
    from app.core.reranking.cross_encoder import rerank as cross_rerank

    top = hits[:p.keep]
    if not top or p.max_add == 0:
        return top
    STATS["q"] += 1
    idx = ctx.idx
    by_doc_title, order, titles = _index_titles(idx)
    have = {h.chunk_id for h in top}
    cand = []
    for h in top:
        i = order.get(h.chunk_id)
        if i is not None and i + 1 < len(idx.units):
            nxt = idx.units[i + 1]
            sp, nsp = h.section_path or [], nxt.section_path or []
            # 같은 절, 또는 같은 상위 절의 바로 다음 하위 절(모델 묶음별로 나뉜 절차)
            if nxt.document_id == h.document_id and (nsp == sp or (p.sibling and len(sp) >= 2 and nsp[:-1] == sp[:-1])) and nxt.chunk_id not in have:
                cand.append(nxt.chunk_id)
        for m in LINK.finditer(h.text or ""):
            for cid in _match(h.document_id, m.group(1), by_doc_title, titles):
                if cid not in have:
                    cand.append(cid)
    cand = list(dict.fromkeys(cand))
    qm = _models(ctx.query.normalized)
    cand = [c for c in cand if not (qm and _other_model(qm, idx.units[order[c]].section_path))]
    if not cand:
        return top
    STATS["cand"] += len(cand)
    model = next(s.params.get("model") for s in ctx.cfg.post if s.op == "rerank")
    results = [ctx.result(cid, 0.0, 0, "link_expand") for cid in cand]
    scored = cross_rerank(ctx.query.normalized, [(r.chunk_id, ctx.hit_text(r)) for r in results], model)
    floor = min(h.score for h in top) - p.margin
    by_id = {r.chunk_id: r for r in results}
    adds = []
    for s in scored:
        if s.rerank_score >= floor and len(adds) < p.max_add:
            adds.append(by_id[s.chunk_id].model_copy(update={"score": s.rerank_score, "rank": len(top) + len(adds) + 1,
                                                              "details": {"link_expand": True}}))
    STATS["added"] += len(adds)
    ctx.note["link_expand"] = {"candidates": len(cand), "added": [a.chunk_id for a in adds]}
    return top + adds


def cfg_n5(base, max_add: int = 2, margin: float = 0.1, sibling: bool = False, keep: int = 4):
    """base(재정렬 포함 설정)에 link_expand 를 재정렬 바로 뒤에 넣고, 문맥 top_k 를 keep + max_add, 토큰 예산을 조각당 700 더한다.
    keep = 재정렬 상위 몇 개를 문맥으로 쓸지 (기본 4, 11/27 #75 진단: 필요한 조각이 5~6위인 문항이 있어 6 시험)."""
    d = base.model_dump(mode="json")
    post = list(d["post"])
    i = next(k for k, s in enumerate(post) if s["op"] == "rerank") + 1
    post.insert(i, {"op": "link_expand", "params": {"keep": keep, "max_add": max_add, "margin": margin, "sibling": sibling}})
    d["post"] = post
    d["context"]["params"]["top_k"] = keep + max_add
    d["context"]["params"]["max_tokens"] = d["context"]["params"].get("max_tokens", 2800) + 700 * (max_add + keep - 4)
    return type(base).model_validate(d)
