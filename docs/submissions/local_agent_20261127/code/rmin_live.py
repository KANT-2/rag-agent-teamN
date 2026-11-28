"""R-min 서버용 (11/27, 랩 가상환경에서 local_agent 가 씀). 판단 규칙·프롬프트·정규식은 rmin_eval.py 와 글자 하나 다르지 않게 복사했다
(rmin_eval 은 submission 가상환경 전용 모듈을 import 해서 서버에서 바로 못 씀). 일치 여부는 rmin_live_check.py 로 확인한다.

랩이 '근거 부족'(insufficient_evidence)으로 답 전체를 거절한 응답에만 쓴다:
 1) 질문만 보고 묻는 항목 수 n 과 항목 목록을 센다 (LLM 호출 1)
 2) 답의 '없음' 문장들이 그 항목 중 몇 개를 '답할 수 없다'고 말하는지 센다 (LLM 호출 2, 없음 문장이 없으면 호출 안 함)
 3) 인용 라벨이 붙은 내용 문장이 있고, 덮인 항목 수 < n 이면 원래 답을 살린다
내용 문장이 하나도 없으면 결론이 '거절 유지'로 정해지므로 호출을 하지 않는다 (판단은 rmin_eval.decide 와 같음).
호출은 랩 공급자(OpenAIProvider._completion)로 보내 collect_usage 가 토큰을 응답 usage 에 합산한다."""
import json
import re

from app.config import get_settings
from app.core.generation.providers import OpenAIProvider

MARK = "[근거 부족]"
GAP = re.compile(r"(확인되지 않|나와 있지 않|설명되어 있지 않|기재되어 있지 않|명시되어 있지 않|안내되어 있지 않|포함되어 있지 않|언급되어 있지 않|적혀 있지 않|"
                 r"찾을 수 없|확인할 수 없|알 수 없|판단할 수 없|계산할 수 없|산출할 수 없|정보가 없|정보는 없|단가가 없|근거에 없|"
                 r"(?:은|는|이|가|도) 없(?:으며|습니다|어|고|다|음))")  # 11/27: '방법은 없으며' 놓침(D5-U2 2회) → 조사+없음 추가
LAB = re.compile(r"\[C\d+\]")
N_SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}, "items": {"type": "array", "items": {"type": "string"}}},
            "required": ["n", "items"], "additionalProperties": False}
N_SYS = "질문이 따로따로 답을 요구하는 항목의 수를 셉니다(같은 대상을 다른 말로 반복한 것은 하나). 질문만 보고 판단합니다. items 에 항목을 짧게 적습니다."
COV_SCHEMA = {"type": "object", "properties": {"missing": {"type": "integer"}, "why": {"type": "string"}}, "required": ["missing", "why"], "additionalProperties": False}
COV_SYS = ("[질문 항목]과 답변 중 '확인할 수 없다/나와 있지 않다'류 [없음 문장]만 봅니다(답의 나머지 내용은 주지 않음). "
           "없음 문장들이 질문 항목 중 몇 개를 '답할 수 없다'고 말하는지 셉니다. 질문이 묻지 않은 부수 사항(다른 도구·추가 정보)이 없다는 문장은 세지 않습니다. "
           "같은 항목을 여러 문장이 말하면 하나로 셉니다.")


def sentences(t: str) -> list[str]:
    t = t.replace(MARK, "\n")
    parts = re.split(r"(?<=[.다])\s+|\n+", t)
    out, buf = [], ""
    for p in parts:
        p = p.strip(" -*")
        if not p:
            continue
        m = re.match(r"((?:\[C\d+\]\s*)+)(.*)$", p, re.S)
        if m and out:  # 조각 앞머리의 라벨은 앞 문장의 근거(11/27: '…입니다. [C1] 다음 문장' 에서 라벨이 다음 문장에 붙던 빈틈)
            out[-1] += " " + m.group(1).strip()
            p = m.group(2).strip()
            if not p:
                continue
        out.append(p)
    return [s for s in out if len(s) >= 4]


def _chat_json(messages, schema, max_output_tokens, key, model):
    """rag_agent.llm.chat_json 과 같은 요청 (strict JSON 스키마, reasoning_effort low)."""
    base_url, api_key = get_settings().openai_endpoint(key)
    body = {"model": model, "messages": messages,
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}},
            "max_completion_tokens": max_output_tokens, "reasoning_effort": "low"}
    data = OpenAIProvider(api_key=api_key, base_url=base_url, timeout=20)._completion(body, [])
    return json.loads((data.get("choices") or [{}])[0].get("message", {}).get("content") or "{}")


def judge(q: str, raw: str, key, model) -> dict:
    ss = sentences(raw)
    gaps = [s for s in ss if GAP.search(s)]
    content = [s for s in ss if not GAP.search(s) and LAB.search(s)]
    if not content:
        return {"keep": False, "why": "근거 붙은 내용 문장 없음", "calls": 0}
    o, calls = None, 0
    for _ in range(3):
        o = _chat_json([{"role": "system", "content": N_SYS}, {"role": "user", "content": q}], N_SCHEMA, 600, key, model)
        calls += 1
        if isinstance(o, dict) and isinstance(o.get("n"), int) and isinstance(o.get("items"), list):
            break
    else:
        return {"keep": False, "why": "항목 수 세기 실패", "calls": calls}
    if gaps:
        c = _chat_json([{"role": "system", "content": COV_SYS},
                        {"role": "user", "content": f"[질문] {q}\n[질문 항목]\n" + "\n".join(f"- {x}" for x in o["items"]) + "\n[없음 문장]\n" + "\n".join(f"- {LAB.sub('', g).strip()}" for g in gaps)}],
                       COV_SCHEMA, 500, key, model)
        calls += 1
        missing = c["missing"]
    else:
        missing = 0
    keep = missing < o["n"]
    return {"keep": keep, "why": f"묻는 항목 중 없음 {missing}/{o['n']}" if keep else "거절 유지", "n": o["n"], "items": o["items"],
            "missing": missing, "calls": calls}
