"""'(색인 제외)' 빈 조각 정리 (11/25, 로컬 전용, 랩 JSON 만 바꾸면 되는 변경).
우리 서버가 뺀 쪽(118쪽)은 랩 JSON 에 본문 '(색인 제외)'만 넣었는데, 섹션 경로가 없어 랩이 자기 파싱의 섹션 경로를 붙였다
→ 그 경로 말(ADF 등)로 검색에 걸려 문맥 자리를 차지. 이제 섹션 경로도 '(색인 제외)'로 준다.
junk-slots / junk-slots-rep : 자리 배분(gen_slots) 기준, 어제 질문 31 (캐시 / 새로 생성)
junk-a-prac                 : A 기준, 연습 세트 61
"""
import json
import sys

import gen_gloss
import gen_mix
import gen_mix4
import gen_slots
from gen_mix import CMP, KEY, WORK

_orig = gen_mix4.content_with_guides


def content_fixed() -> str:
    pages = json.loads(_orig())["pages"]
    n = 0
    for p in pages:
        if not p.get("blocks") and p.get("text") == "(색인 제외)":
            p["section_path"] = ["(색인 제외)"]
            n += 1
    print(f"빈 쪽에 섹션 경로 '(색인 제외)' 넣음: {n}쪽", flush=True)
    return json.dumps({"pages": pages}, ensure_ascii=False)


def main() -> None:
    names = sys.argv[1:] or ["junk-slots", "junk-slots-rep", "junk-a-prac"]
    content = content_fixed()
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    day1 = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    prac = [json.loads(x) for x in (CMP / "submission" / "eval" / "practice_v3.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for name in names:
        if name.startswith("junk-slots"):
            cfg = gen_slots.variant("slots-rep" if name.endswith("rep") else "slots-a", content)
            qs, out = day1, CMP / "private_day1" / f"gen_lab-{name}-day1.jsonl"
        else:
            cfg = gen_gloss.variant("a", content)
            qs, out = prac, CMP / f"gen_lab-{name}.jsonl"
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version} 조각 {built.chunk_count}개", flush=True)
        gen_gloss.run(name, cfg, built.index_version, qs, out)


if __name__ == "__main__":
    main()
