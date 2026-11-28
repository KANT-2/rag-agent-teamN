"""가설 시험 (11/24 밤, 로컬 전용). 기준 = 랩 사이트 '비교 B' (우리 조각+가이드, v3.1s, 2500토큰, 하이브리드, 페이지 검사 끔).
한 번에 한 조건만 바꾼다. 모두 랩 화면 설정만으로 옮길 수 있는 것.
h1-ctx8 : 문맥 5개·3000토큰 → 8개·6000토큰                  (Lost in the Middle 주의, 두 가지 묻는 질문)
h2-nb1  : 후처리 '이웃 청크로 확장' 앞뒤 1개·같은 섹션 + 문맥 6000토큰 (Small-to-Big·Sentence-Window, 쪽 넘는 표·절차)
"""
import json
import sys

import gen_mix
import gen_mix4
import gen_v31s
from gen_mix import CMP, GEN, KEY, WORK, Step, cfg_for


def base_cfg(content: str):
    cfg = cfg_for("srv-in-lab", content)
    cfg.prompt = Step(op="custom", params={"system": gen_v31s.SYSTEM_V31S, "user_template": gen_mix.U})
    cfg.generation = Step(op="openai", params={"model": GEN, "max_output_tokens": 2500, "retry_without_reasoning": True})
    cfg.validation = [Step(op="citations", params={"check_pages": False})]
    return cfg


def variant(name: str, content: str):
    cfg = base_cfg(content)
    if name == "h1-ctx8":
        cfg.context = Step(op="budget", params={"top_k": 8, "max_tokens": 6000})
    elif name == "h2-nb1":
        cfg.post = [Step(op="expand_neighbors", params={"window": 1, "same_section": True})]
        cfg.context = Step(op="budget", params={"top_k": 5, "max_tokens": 6000})
    else:
        raise SystemExit(f"모르는 가설 {name}")
    return type(cfg).model_validate(cfg.model_dump(mode="json"))


def main() -> None:
    names = sys.argv[1:] or ["h1-ctx8", "h2-nb1"]
    content = gen_mix4.content_with_guides()
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    questions = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for name in names:
        cfg = variant(name, content)
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version} | 후처리 {[p.op for p in cfg.post]} | 문맥 {cfg.context.params}", flush=True)
        gen_mix4._run(name, cfg, built.index_version, questions)


if __name__ == "__main__":
    main()
