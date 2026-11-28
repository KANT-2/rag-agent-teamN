"""설명서 용어 사전으로 질문 넓히기 (11/25, 로컬 전용). 토큰 0 (AI 호출 없음).
랩 '질문 처리'의 정규식 치환(regex_replace)만으로 옮길 수 있다: 질문에 사용자 말이 있으면 설명서 말을 뒤에 덧붙인다(지우지 않음).
사전은 실패 문항에 맞추지 않고, 설명서 장(용지 넣기·스캔·사양·비품·네트워크·유지보수)의 용어 중 사용자 말과 다른 것을 넓게 골랐다.
기준 = A (v2, 답 800, 문맥 4개·2500). 두 세트로 본다: 어제 질문 31개(로컬 전용) + 연습 세트 61개(우리 조각으로 만든 다른 질문).
a-prac  : 연습 세트 A 기준점
gl-day1 : 어제 질문 + 사전
gl-prac : 연습 세트 + 사전
"""
import json
import sys
import time

import gen_hyp2
import gen_mix
import gen_mix4
from gen_mix import CMP, GEN, KEY, VARIANTS, WORK, Step, cfg_for

# (사용자가 쓸 법한 말 정규식, 덧붙일 설명서 말)
GLOSSARY = [
    (r"보조\s*급지|수동\s*급지|수동\s*공급|별도\s*급지|추가\s*급지", "수동 급지 슬롯 다용도 용지함"),
    (r"원본\s*급지|문서\s*급지|자동\s*급지|원고\s*급지|급지\s*장치", "ADF 자동 문서 공급장치"),
    (r"원고대|평판|유리면|스캔\s*유리", "스캐너 유리"),
    (r"첫\s*장|첫\s*페이지|첫\s*출력", "첫장 인쇄 시간 첫 복사본 출력 시간"),
    (r"전력\s*소모|전기\s*사용|소비\s*전력|전력\s*사용", "소비 전력"),
    (r"소음|시끄", "음압 음향 출력"),
    (r"무게|몇\s*kg|몇\s*킬로", "중량"),
    (r"토너.{0,6}(수명|용량|몇\s*장|몇\s*페이지)|(수명|용량).{0,6}토너", "토너 카트리지 대략적인 수명 페이지 출력량 비품"),
    (r"드럼.{0,6}(수명|교체|몇\s*장)", "드럼 유니트 대략적인 수명 비품"),
    (r"잉크.{0,6}(수명|용량|몇\s*장|몇\s*페이지|출력량)", "잉크 병 출력량 비품"),
    (r"소모품|교체\s*부품", "비품"),
    (r"와이파이|wifi|wi-fi|무선\s*인터넷|무선\s*연결", "무선 LAN Wi-Fi"),
    (r"유선\s*랜|이더넷|랜선|LAN\s*케이블", "유선 LAN 10Base-T/100Base-TX"),
    (r"USB\s*(메모리|드라이브|저장)", "USB 플래시 드라이브"),
    (r"운영\s*체제|OS|윈도우|맥\s*OS|맥북", "지원되는 운영 체제 Windows macOS"),
    (r"인쇄\s*속도|분당|몇\s*장\s*인쇄", "인쇄 속도 페이지/분"),
    (r"해상도|dpi", "Resolution(해상도)"),
    (r"용지함.{0,6}(용량|몇\s*장|몇\s*매|최대)|(몇\s*장|몇\s*매).{0,6}넣", "용지함 용량 최대 매"),  # 낱말 뒤 붙이기로 고친 뒤 다시 넣음 (모델 해당 문항 문맥 그대로 확인)
    (r"종이\s*걸림|종이가\s*끼|용지가\s*끼|용지\s*걸림", "용지 걸림 Paper Jam"),
    (r"초기화|리셋", "재설정"),
    (r"절전|대기\s*전력", "절전 모드 최대 절전"),
]


APPEND_AT_END = False  # 11/25: 끝에 붙이면 질문 벡터가 바뀌어 첫 복사 근거가 빠짐 → 사용자 말 바로 뒤에 두되 낱말 끝까지 포함해 쪼개지 않음


def query_steps() -> list[dict]:
    steps = [{"op": "normalize", "params": {"lowercase": False}}]
    if APPEND_AT_END:  # 질문 어디에든 사용자 말이 있으면(앞에서 미리 보기) 질문 전체 끝에 설명서 말을 붙인다
        steps += [{"op": "regex_replace", "params": {"pattern": f"^(?=[\\s\\S]*(?:{pat}))([\\s\\S]*)$", "replace": r"\g<1> " + add}}
                  for pat, add in GLOSSARY]
    else:
        # 사용자 말 + 그 낱말의 나머지(공백 전까지)를 잡아, 낱말 뒤에 설명서 말을 붙인다 ('넣을' 이 '넣 … 을' 로 쪼개지지 않게)
        steps += [{"op": "regex_replace", "params": {"pattern": f"((?:{pat})\\S*)", "replace": r"\g<1> " + add}} for pat, add in GLOSSARY]
    steps.append({"op": "detect_models", "params": {}})
    return steps


def variant(name: str, content: str):
    cfg = cfg_for("srv-in-lab", content)
    cfg.prompt = VARIANTS["mix-v2"][0]
    cfg.generation = Step(op="openai", params={"model": GEN, "retry_without_reasoning": True})
    cfg.validation = [Step(op="citations", params={"check_pages": False})]
    cfg.context = Step(op="budget", params={"top_k": 4, "max_tokens": 2500})
    d = cfg.model_dump(mode="json")
    if name.startswith("gl"):
        d["query"] = query_steps()
    return type(cfg).model_validate(d)


def run(name, cfg, index_version, questions, out_path):
    runner = gen_mix.runner
    with out_path.open("w", encoding="utf-8") as out:
        for i, q in enumerate(questions, start=1):
            t1 = time.perf_counter()
            status, error = "ok", None
            try:
                res = gen_mix.run_query(q["question"], cfg, index_version, "compare", openai_api_key=KEY, include_context=True)
                if res.get("error"):
                    raise RuntimeError(str(res["error"])[:300])
                g = res["generation"]
                usage = gen_mix.ProviderUsage(generation_calls=1, input_tokens=g.get("input_tokens", 0), output_tokens=g.get("output_tokens", 0))
                resp = runner._response(res, usage, GEN, gen_mix.EMB)
                retrieved = [{"doc": r["document_id"], "pages": r.get("pdf_pages") or [r["pdf_page"]]} for r in res.get("retrieval", [])[:10]]
                diag = {"raw_answer": runner.LABEL_RE.sub("", g.get("answer") or "").strip(), "query": res.get("query", {}).get("normalized")}
            except Exception as exc:  # noqa: BLE001
                status, error = "error", f"{type(exc).__name__}: {exc}"[:300]
                resp = {"answer": runner.ABSTAIN_ANSWER, "evidence": [], "abstained": True, "retrieved_chunk_ids": [], "usage": {"total_tokens": 0}}
                retrieved, diag = [], {}
            out.write(json.dumps({"id": q["id"], "status": status, "error": error, "ms": round((time.perf_counter() - t1) * 1000),
                                  "response": resp, "retrieved": retrieved, "diag": diag}, ensure_ascii=False) + "\n")
            out.flush()
            print(f"[{name}] {i}/{len(questions)} {q['id']} {status}", flush=True)


def main() -> None:
    import re
    names = sys.argv[1:] or ["gl-day1", "a-prac", "gl-prac"]
    content = gen_mix4.content_with_guides()
    pdfs = sorted((WORK / "data" / "pdfs").glob("*.pdf")) + sorted(gen_mix4.SRV_RAW.glob("QSG-*.pdf"))
    sets = {"day1": (CMP / "private_day1" / "day1_dev.jsonl", lambda n: CMP / "private_day1" / f"gen_lab-{n}-day1.jsonl"),
            "prac": (CMP / "submission" / "eval" / "practice_v3.jsonl", lambda n: CMP / f"gen_lab-{n}.jsonl")}
    for name in names:
        qfile, outp = sets[name.split("-")[-1]]
        questions = [json.loads(x) for x in qfile.read_text(encoding="utf-8").splitlines() if x.strip()]
        hit = sum(any(re.search(p, q["question"], re.I) for p, _ in GLOSSARY) for q in questions)
        cfg = variant(name, content)
        built = gen_mix.build_index(cfg, "compare", pdfs=pdfs, openai_api_key=KEY)
        print(f"[색인] {name}: {built.index_version} | 질문 {len(questions)}개 중 사전에 걸리는 질문 {hit}개", flush=True)
        run(name, cfg, built.index_version, questions, outp(name))


if __name__ == "__main__":
    main()
