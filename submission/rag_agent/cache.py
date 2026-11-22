"""답변 캐시 (EXP-004, 발제문 STEP 5 필수 최적화 중 '캐싱').

같은 질문(공백·대소문자 정리 후) + 같은 실험 설정 + 같은 생성·임베딩 모델 + 같은 색인이면
저장된 답(answer, evidence, abstained, retrieved_chunk_ids)을 그대로 돌려준다.
적중이면 LLM·임베딩을 부르지 않으므로 토큰 0, 지연이 거의 0 이 된다.

- 기본은 꺼짐(CACHE_MODE=off). 공식 평가는 "질문끼리 정보를 이어 쓰지 말 것"이 규칙이라,
  공식 서버에서 켤지는 운영진 Q&A 로 확인한 뒤 정한다. 실험에서는 적중·미적중을 나눠 잰다.
- 저장 위치: cache/answers.jsonl (Git 제외)
"""

import hashlib
import json
import threading

from .config import CACHE_DIR, EMBEDDING_MODEL, GENERATION_MODEL, current_settings

_lock = threading.Lock()
_mem: dict[str, dict] | None = None
_PATH = CACHE_DIR / "answers.jsonl"
_KEEP = ("answer", "evidence", "abstained", "retrieved_chunk_ids")


def _index_version() -> str:
    from .retrieval import get_index  # 순환 import 방지

    return get_index().meta.get("built_at", "")


def key(question: str) -> str:
    settings = {k: v for k, v in current_settings().items() if k != "CACHE_MODE"}
    payload = {
        "q": " ".join(question.split()).lower(),
        "settings": settings,
        "gen": GENERATION_MODEL,
        "emb": EMBEDDING_MODEL,
        "index": _index_version(),
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _load() -> dict[str, dict]:
    global _mem
    if _mem is None:
        _mem = {}
        if _PATH.exists():
            for line in _PATH.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                    _mem[rec["key"]] = rec["value"]
                except Exception:
                    continue
    return _mem


def get(question: str) -> dict | None:
    with _lock:
        return _load().get(key(question))


def put(question: str, result: dict) -> None:
    value = {k: result[k] for k in _KEEP if k in result}
    k = key(question)
    with _lock:
        mem = _load()
        if k in mem:
            return
        mem[k] = value
        CACHE_DIR.mkdir(exist_ok=True)
        with _PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"key": k, "value": value}, ensure_ascii=False) + "\n")
