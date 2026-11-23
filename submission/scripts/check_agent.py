"""Team Agent API 형식 검사 (Portal 공지 621 기준). 표준 라이브러리만 쓴다.

예)
  python scripts/check_agent.py                                   # 로컬 서버(127.0.0.1:8001)를 예시 질문으로 검사
  python scripts/check_agent.py --questions dev_questions.json    # 질문 파일로 검사
  python scripts/check_agent.py --base-url https://xxxx.ngrok-free.app --submit   # 제출 주소 규칙까지 검사

질문 파일: ["질문", ...] 또는 [{"question": "..."}, ...] 형태의 .json, 또는 한 줄에 하나씩인 .jsonl
문제가 하나라도 있으면 종료 코드 1.
"""

import argparse
import ipaddress
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

DOCUMENT_IDS = {"MAN-INKJET-CVT830", "MAN-LASER-CVL2508"}
LIMIT_SEC = 60.0
HEALTH_LIMIT_SEC = 10.0
MAX_BYTES = 64 * 1024
BLOCKED_PORTS = {22, 3389, 5432, 3306}

SAMPLE_QUESTIONS = [
    "MFC-L2805DW의 피크 소비 전력은 얼마입니까?",
    "용지 걸림이 발생했을 때 해결 방법을 알려 주세요.",
    "HL-L2464DW 토너 카트리지 교체 방법은?",
    "DCP-T830DW와 DCP-T835DW의 차이는 무엇인가요?",
    "MFC-T930DW의 출시 가격은 얼마인가요?",  # 설명서에 없는 질문 (거부가 맞음)
]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # 리다이렉트를 따라가지 않고 3xx 그대로 받는다


_OPENER = urllib.request.build_opener(_NoRedirect)


def _request(method: str, url: str, body: dict | None, timeout: float):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    # ngrok 무료 주소는 안내 화면을 먼저 보여 주므로 건너뛰는 헤더를 붙인다 (Runner 와 같은 조건은 아님)
    headers["ngrok-skip-browser-warning"] = "1"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    started = time.perf_counter()
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read(), time.perf_counter() - started, None
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read(), time.perf_counter() - started, None
    except Exception as e:  # 접속 실패, 시간 초과 등
        return None, "", b"", time.perf_counter() - started, f"{type(e).__name__}: {e}"


def check_address(base_url: str) -> list[str]:
    """제출 주소 규칙 (공지 621 3번·10번)."""
    problems = []
    u = urlparse(base_url)
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https"):
        problems.append("주소는 http:// 또는 https:// 로 시작해야 합니다")
    if u.path not in ("", "/") or u.query:
        problems.append("경로 없이 scheme://host:port 만 내야 합니다")
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or u.scheme == "file":
        problems.append(f"{host} 는 제출할 수 없는 주소입니다 (실제 IP나 터널 주소 필요)")
    if u.port in BLOCKED_PORTS:
        problems.append(f"{u.port} 포트는 쓸 수 없습니다")
    try:
        is_private = ipaddress.ip_address(host).is_private
    except ValueError:
        is_private = False
    if not is_private and u.scheme != "https":
        problems.append("외부 주소는 https:// 여야 합니다")
    return problems


def check_health(base_url: str) -> list[str]:
    status, ctype, raw, elapsed, err = _request("GET", f"{base_url}/health", None, HEALTH_LIMIT_SEC)
    if err:
        return [f"/health 접속 실패: {err}"]
    problems = []
    if status != 200:
        problems.append(f"/health 상태 코드 {status} (200 이어야 함)")
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or data.get("status") != "ok":
            problems.append('/health 응답에 {"status": "ok"} 가 없습니다')
    except Exception:
        problems.append("/health 응답이 JSON 이 아닙니다")
    if elapsed > HEALTH_LIMIT_SEC:
        problems.append(f"/health 가 {elapsed:.1f}초 걸렸습니다 (10초 안이어야 함)")
    return problems


def validate_invoke(status, ctype: str, raw: bytes, elapsed: float) -> tuple[list[str], list[str], dict | None]:
    """공지 621 5번의 형식 오류 목록을 그대로 확인한다. (문제, 경고, 파싱된 응답)"""
    problems, warnings = [], []
    if status != 200:
        problems.append(f"상태 코드 {status} (200 이어야 함)")
    if "application/json" not in ctype.lower():
        problems.append(f"Content-Type 이 application/json 이 아님 ({ctype or '없음'})")
    if len(raw) > MAX_BYTES:
        problems.append(f"응답이 {len(raw)} 바이트 (64KB 이하여야 함)")
    if elapsed > LIMIT_SEC:
        problems.append(f"{elapsed:.1f}초 걸림 (60초 넘으면 0점)")
    elif elapsed > LIMIT_SEC * 0.75:
        warnings.append(f"{elapsed:.1f}초 걸림 (60초 제한에 가까움)")

    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        problems.append("JSON 이 아니거나 UTF-8 이 아님")
        return problems, warnings, None
    if not isinstance(data, dict):
        problems.append("응답이 JSON 객체가 아님")
        return problems, warnings, None

    answer = data.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        problems.append("answer 가 없거나 빈 문자열")

    evidence = data.get("evidence")
    if not isinstance(evidence, list):
        problems.append("evidence 가 없거나 배열이 아님")
    else:
        for i, item in enumerate(evidence):
            if not isinstance(item, dict):
                problems.append(f"evidence[{i}] 가 객체가 아님")
                continue
            doc_id = item.get("document_id")
            if not isinstance(doc_id, str):
                problems.append(f"evidence[{i}].document_id 가 문자열이 아님")
            elif doc_id not in DOCUMENT_IDS:
                warnings.append(f"evidence[{i}].document_id '{doc_id}' 는 공지 529 문서 ID 가 아님 (채점 불가)")
            page = item.get("pdf_page")
            if page is not None and (isinstance(page, bool) or not isinstance(page, int)):
                problems.append(f"evidence[{i}].pdf_page 가 정수/null 이 아님 ({page!r})")
        if len(evidence) > 5:
            warnings.append(f"evidence 가 {len(evidence)}개 (앞 5개만 채점)")

    # 규격 v2: 11/24 09:00부터 usage(model·input/output/total tokens)와 usage.embedding_model 필수
    usage = data.get("usage")
    if not isinstance(usage, dict):
        problems.append("usage 가 없음 (11/24 09:00부터 사전 테스트 FAIL)")
    else:
        for key in ("model", "embedding_model"):
            if not isinstance(usage.get(key), str) or not usage[key]:
                problems.append(f"usage.{key} 가 없거나 문자열이 아님")
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            v = usage.get(key)
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                problems.append(f"usage.{key} 가 0 이상의 정수가 아님 ({v!r})")
        if usage.get("model") not in (None, "gpt-6-luna"):
            warnings.append(f"usage.model 이 공식 모델 gpt-6-luna 가 아님 ({usage.get('model')})")
        if usage.get("embedding_model") not in (None, "text-embedding-3-small"):
            warnings.append(f"usage.embedding_model 이 공식 모델 text-embedding-3-small 이 아님 ({usage.get('embedding_model')})")
        # 규격 13절 + 11/24 Day-2 공지: cache_hit 는 true/false (문자열 "true"·null 은 인정 안 됨)
        if "cache_hit" not in usage:
            warnings.append("usage.cache_hit 가 없음 (규격상 선택이지만 11/24 Day-2 공지는 반환 요청)")
        elif not isinstance(usage["cache_hit"], bool):
            problems.append(f"usage.cache_hit 가 true/false 가 아님 ({usage['cache_hit']!r})")
        elif usage["cache_hit"] and usage.get("total_tokens"):
            problems.append("usage.cache_hit 가 true 인데 토큰이 0이 아님 (캐시 적중은 LLM 을 부르지 않았을 때만)")

    if "abstained" in data and not isinstance(data["abstained"], bool):
        problems.append("abstained 가 true/false 가 아님")
    ids = data.get("retrieved_chunk_ids")
    if ids is not None:
        if not isinstance(ids, list) or not all(isinstance(c, str) for c in ids):
            problems.append("retrieved_chunk_ids 가 문자열 배열이 아님")
        elif len(ids) > 20:
            problems.append(f"retrieved_chunk_ids 가 {len(ids)}개 (최대 20개)")
    return problems, warnings, data


def load_questions(path: str | None) -> list[str]:
    if not path:
        return SAMPLE_QUESTIONS
    text = Path(path).read_text(encoding="utf-8-sig")
    if path.endswith(".jsonl"):
        items = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        items = json.loads(text)
        if isinstance(items, dict):
            items = items.get("questions", [])
    questions = []
    for it in items:
        if isinstance(it, str):
            questions.append(it)
        elif isinstance(it, dict):
            q = it.get("question") or it.get("질문")
            if isinstance(q, str):
                questions.append(q)
    return questions


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, round(p / 100 * len(ordered) + 0.5) - 1))
    return ordered[k]


def main() -> int:
    ap = argparse.ArgumentParser(description="Team Agent API 형식 검사")
    ap.add_argument("--base-url", default="http://127.0.0.1:8001")
    ap.add_argument("--questions", help="질문 파일 (.json / .jsonl)")
    ap.add_argument("--submit", action="store_true", help="제출 주소 규칙까지 검사")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")
    failed = False

    print(f"[대상] {base}")
    if args.submit:
        addr = check_address(base)
        print("[주소 규칙] " + ("OK" if not addr else "실패"))
        for p in addr:
            print(f"  - {p}")
        failed |= bool(addr)

    health = check_health(base)
    print("[/health] " + ("OK" if not health else "실패"))
    for p in health:
        print(f"  - {p}")
    if health:
        return 1

    questions = load_questions(args.questions)
    latencies: list[float] = []
    n_ok = 0
    print(f"[/agent/invoke] 질문 {len(questions)}개")
    for i, q in enumerate(questions, 1):
        body = {"question": q, "request_id": f"check-{int(time.time())}-{i}"}
        status, ctype, raw, elapsed, err = _request("POST", f"{base}/agent/invoke", body, LIMIT_SEC)
        if err:
            problems, warnings, data = [f"접속 실패: {err}"], [], None
        else:
            problems, warnings, data = validate_invoke(status, ctype, raw, elapsed)
            latencies.append(elapsed)
        mark = "OK  " if not problems else "실패"
        n_ok += not problems
        failed |= bool(problems)
        summary = ""
        if data:
            ans = str(data.get("answer", "")).replace("\n", " ")
            summary = f"거부={data.get('abstained')} 근거={len(data.get('evidence') or [])}개 | {ans[:40]}"
        print(f"  {mark} {i:>3} {elapsed * 1000:>7.0f}ms  {q[:30]:<30}  {summary}")
        for p in problems:
            print(f"        - 문제: {p}")
        for w in warnings:
            print(f"        - 경고: {w}")

    if latencies:
        ms = [x * 1000 for x in latencies]
        print(
            f"[요약] 형식 통과 {n_ok}/{len(questions)} | 평균 {sum(ms) / len(ms):.0f}ms"
            f" P50 {percentile(ms, 50):.0f}ms P95 {percentile(ms, 95):.0f}ms"
        )
    print("결과: " + ("문제 있음" if failed else "모두 통과"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
