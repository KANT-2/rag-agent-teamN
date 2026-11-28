"""가설 A: 같은 절차의 질문 모델 분기 연결 (11/27, 로컬 전용, 시험용 후처리 단계). 기준: private_day1/proc_link/criteria.md
재정렬 상위 keep 개 조각을 순위대로 보며, 조각이 '절차 묶음'(같은 상위 절 아래 모델군 분기 절이 있음)에 속하면
그 묶음의 ① 분기 없는 머리 조각 ② 질문의 대상 모델이 적용 모델에 든 분기 조각을 색인 순서대로 붙인다(최대 max_add).
다른 모델군 분기 조각은 붙이지 않는다. 질문에 대상 모델이 없으면 붙이지 않는다. N5(link_expand) 자리에 넣어 쓴다."""
import re

from pydantic import BaseModel, Field

from app.operators import operator

TARGETS = {"DCP-T530DW", "DCP-T730DW", "DCP-T830DW", "DCP-T835DW", "MFC-T930DW",
           "HL-L2464DW", "DCP-L2605DW", "DCP-L2640DW", "MFC-L2805DW", "MFC-L2885DW"}
CODE = re.compile(r"(?:DCP|MFC|HL)-[A-Z]?\d{3,4}[A-Z]*")
BRANCH = re.compile(r"^(?:(?:DCP|MFC|HL)-[A-Z]?\d{0,4}[A-Z]*/?)+$")
_GROUPS: dict = {}


class Params(BaseModel):
    keep: int = Field(6, ge=1, le=10)
    max_add: int = Field(4, ge=0, le=6)
    after_link: bool = Field(False, description="N5(link_expand) 뒤에 둘 때 True: 들어온 조각(상위 keep + N5 추가)을 모두 유지하고, 절차 묶음은 상위 keep 개에서만 찾는다")


def _is_branch(u) -> bool:
    sp = u.section_path or []
    return bool(sp) and bool(BRANCH.match(sp[-1].strip()))


def _key(u):
    sp = tuple(u.section_path or [])
    return (u.document_id, sp[:-1] if _is_branch(u) else sp)


def _groups(idx):
    if idx.index_version not in _GROUPS:
        pos, by_key = {}, {}
        for i, u in enumerate(idx.units):
            pos[u.chunk_id] = i
            by_key.setdefault(_key(u), []).append(i)
        _GROUPS[idx.index_version] = (pos, by_key)
    return _GROUPS[idx.index_version]


def members(idx, cid, qm):
    pos, by_key = _groups(idx)
    if cid not in pos:
        return []
    g = by_key.get(_key(idx.units[pos[cid]]), [])
    if not any(_is_branch(idx.units[i]) for i in g):
        return []
    return [idx.units[i].chunk_id for i in g
            if not _is_branch(idx.units[i]) or set(idx.units[i].applicable_models or []) & qm]


@operator("post", "proc_link", "절차 분기 연결 (시험용)", Params,
          "상위 조각이 속한 절차에서 질문 모델 분기의 조각을 순서대로 붙인다", result_level="mixed")
def proc_link(hits, p: Params, ctx):
    top = list(hits) if p.after_link else hits[:p.keep]
    qm = {m for m in CODE.findall(ctx.query.normalized or "") if m in TARGETS}
    if not qm or p.max_add == 0:
        return top
    have = {h.chunk_id for h in top}
    adds = []
    for h in top[:p.keep]:
        for cid in members(ctx.idx, h.chunk_id, qm):
            if cid not in have and len(adds) < p.max_add:
                have.add(cid)
                adds.append(ctx.result(cid, 0.0, len(top) + len(adds) + 1, "proc_link", {"proc_link": True}))
    ctx.note["proc_link"] = {"added": [a.chunk_id for a in adds]}
    return top + adds


def cfg_proc(server_cfg, keep: int = 6, max_add: int = 4):
    """지금 서버 설정(link_expand 포함)에서 link_expand 자리를 proc_link 로 바꾸고 문맥 top_k = keep + max_add."""
    d = server_cfg.model_dump(mode="json")
    post = []
    for s in d["post"]:
        post.append({"op": "proc_link", "params": {"keep": keep, "max_add": max_add}} if s["op"] == "link_expand" else s)
    d["post"] = post
    old_k = d["context"]["params"]["top_k"]
    d["context"]["params"]["top_k"] = keep + max_add
    d["context"]["params"]["max_tokens"] = d["context"]["params"]["max_tokens"] + 700 * (keep + max_add - old_k)
    return type(server_cfg).model_validate(d)


def cfg_proc2(server_cfg, keep: int = 6, max_add: int = 4):
    """A2: 지금 서버 설정은 그대로(N5 link_expand 포함) 두고, link_expand 바로 뒤에 proc_link(after_link) 를 넣는다. 문맥 top_k += max_add."""
    d = server_cfg.model_dump(mode="json")
    post = []
    for s in d["post"]:
        post.append(s)
        if s["op"] == "link_expand":
            post.append({"op": "proc_link", "params": {"keep": keep, "max_add": max_add, "after_link": True}})
    d["post"] = post
    d["context"]["params"]["top_k"] += max_add
    d["context"]["params"]["max_tokens"] += 700 * max_add
    return type(server_cfg).model_validate(d)
