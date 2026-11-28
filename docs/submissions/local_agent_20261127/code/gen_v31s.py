"""v3.1s (11/24 밤, 로컬 전용): v3.1 의 메모·Self-RAG 점검 규칙을 '속으로 하고 최종 답만 출력'으로 바꾼 판.
메모를 떼는 코드(openai_con)가 필요 없어서 랩 화면 '직접 쓴 지시문'만으로 넣을 수 있다.
조건은 랩 사이트 작업(mix4-v2)과 같고 프롬프트와 최대 출력 토큰(800 → 2500, v3.1 시험과 같음)만 다르다.
"""
import json
import sys

import gen_mix
import gen_mix4
from gen_mix import CMP, GEN, KEY, VARIANTS, WORK, Step, cfg_for

R, U = gen_mix.R, gen_mix.U
SILENT_31 = (
    "\n\n답하기 전에 다음을 속으로 점검하십시오 (점검 내용은 출력하지 마십시오).\n"
    "① 근거마다: 질문과 관련 있는지, 적용 모델에 질문 모델이 포함되는지, 질문이 묻는 값·절차가 있는지.\n"
    "② Self-RAG 판정: 질문 모델에 대해 답이 근거로 '완전히 뒷받침' / '일부만 뒷받침' / '뒷받침 없음' 중 무엇인지. "
    "질문한 기능을 다루는 근거의 적용 모델(또는 '관련 모델:' 줄)에 질문 모델이 없다는 사실이 근거에 있으면 "
    "'해당하지 않습니다'라는 답이 그 근거로 '완전히 뒷받침'되는 것으로 보고 규칙 3대로 답하십시오. "
    "질문한 기능을 다루는 근거 자체가 없을 때만 '뒷받침 없음'입니다.\n"
    "③ '뒷받침 없음'이면 첫 줄을 [근거 부족] 으로 쓰고, '일부만 뒷받침'이면 근거가 있는 부분만 답하고 나머지는 "
    "'설명서에 나와 있지 않습니다'라고 쓰십시오. 답변에 쓰는 숫자·단위·모델명·코드는 근거에 적힌 그대로 옮기십시오.\n"
    "출력에는 [메모]·[점검] 없이 최종 답변만 쓰십시오."
)
SYSTEM_V31S = R + SILENT_31


def main() -> None:
    name = (sys.argv[1:] or ["mix4-v31s"])[0]
    content = gen_mix4.content_with_guides()
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    questions = [json.loads(x) for x in (CMP / "private_day1" / "day1_dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    cfg = cfg_for("srv-in-lab", content)
    cfg.prompt = Step(op="custom", params={"system": SYSTEM_V31S, "user_template": U})
    cfg.generation = Step(op="openai", params={"model": GEN, "max_output_tokens": 2500, "retry_without_reasoning": True})
    cfg.validation = [Step(op="citations", params={"check_pages": False})]
    cfg = type(cfg).model_validate(cfg.model_dump(mode="json"))
    (CMP / "lab_input" / "prompt_v31s_system.txt").write_text(SYSTEM_V31S, encoding="utf-8")
    built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
    print(f"[색인] {name}: {built.index_version} 조각 {built.chunk_count}개 | 지시문 {len(SYSTEM_V31S)}자", flush=True)
    gen_mix4._run(name, cfg, built.index_version, questions)


if __name__ == "__main__":
    main()
