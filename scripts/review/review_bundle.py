"""GPT 검수용 묶음(docs/reviews/<날짜>-<이름>/)을 만들고 검사한다. 표준 라이브러리만 쓴다.

    python scripts/review/review_bundle.py init parsing-abcd
    python scripts/review/review_bundle.py test docs/reviews/20261124-parsing-abcd -- python -m pytest -q
    python scripts/review/review_bundle.py check docs/reviews/20261124-parsing-abcd
    python scripts/review/review_bundle.py check --all

test 는 명령을 실행해 tests.json·env.json·logs/ 를 갱신한다(출력은 비밀값을 가린 뒤 꼬리만 저장).
check 는 필수 파일·보고서 필수 절·채우지 않은 자리표시·비밀값·금지 파일·테스트 SHA 를 확인하고,
문제가 있으면 0 이 아닌 코드로 끝난다.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REVIEWS = ROOT / "docs" / "reviews"
TEMPLATE = REVIEWS / "_template"

REQUIRED_FILES = ("REPORT.md", "metrics.json", "failures.csv", "tests.json", "env.json")
REQUIRED_SECTIONS = (
    "요약", "무엇을 바꿨나", "왜", "고정 조건", "측정값과 증거", "반대 결과",
    "결정", "다음 실험과의 연결", "테스트", "실행 환경", "커밋", "검증되지 않은 항목", "GPT 검수 요청",
)
FAILURE_COLUMNS = ("id", "target", "severity", "symptom", "evidence", "status")
PLACEHOLDER = "<!-- TODO"
# 검수 묶음에 들어오면 안 되는 파일 (원본·파생 데이터·키)
FORBIDDEN_SUFFIXES = {".pdf", ".npy", ".npz", ".parquet", ".sqlite", ".db", ".pem", ".key", ".p12", ".env", ".zip"}
MAX_FILE_BYTES = 1_000_000
LOG_TAIL_LINES = 60
# 이 커밋 뒤에 바뀌어도 되는 경로 (보고서 자체)
DOC_PATHS = ("docs/reviews/", "HANDOFF.md")

SECRET_PATTERNS = [
    ("OpenAI 키", re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{20,}")),
    ("랩 API 키", re.compile(r"rlab_[A-Za-z0-9_-]{16,}")),
    ("GitHub 토큰", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}")),
    ("Google 키", re.compile(r"AIza[0-9A-Za-z_-]{30,}")),
    ("AWS 키", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("개인 키", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Bearer 토큰", re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("비밀값 대입", re.compile(r"(?i)\b(?:api[_-]?key|secret|password|token)\b\s*[:=]\s*['\"]?[A-Za-z0-9._~+/-]{12,}")),
    ("이메일", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("로컬 사용자 경로", re.compile(r"(?i)(?:[A-Z]:[\\/]+Users[\\/]+[^\\/\s]+|/(?:home|Users)/[^/\s]+)")),
]
# 저장소에 이미 공개된 주소·서명은 허용
ALLOWED_EMAILS = {"noreply@anthropic.com"}


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False).stdout.strip()


def redact(text: str) -> str:
    for name, pattern in SECRET_PATTERNS:
        if name == "이메일":
            text = pattern.sub(lambda m: m.group(0) if m.group(0) in ALLOWED_EMAILS else "<이메일>", text)
        elif name == "로컬 사용자 경로":
            text = pattern.sub("<HOME>", text)
        else:
            text = pattern.sub(f"<{name} 가림>", text)
    return text


def _dirty_files() -> list[str]:
    """커밋 안 된 코드 변경 (검수 문서 경로 제외). _git 은 앞뒤 공백을 지우므로 여기서는 쓰지 않는다
    (porcelain 첫 줄의 ' M' 공백이 사라지면 경로 첫 글자가 잘린다)."""
    out = subprocess.run(["git", "status", "--porcelain", "-z"], cwd=ROOT, capture_output=True, check=False).stdout
    paths = [entry[3:].decode("utf-8", "replace") for entry in out.split(b"\0") if len(entry) > 3]
    return [path for path in paths if not path.startswith(DOC_PATHS)]


def environment() -> dict:
    packages = {}
    for name in ("pymupdf", "pdfplumber", "pymupdf4llm", "pytest", "fastapi", "numpy", "kiwipiepy"):
        try:
            from importlib.metadata import version
            packages[name] = version(name)
        except Exception:  # noqa: BLE001 — 설치 안 된 패키지는 생략
            continue
    return {
        "commit": _git("rev-parse", "HEAD"),
        "branch": _git("branch", "--show-current"),
        "dirty_files": _dirty_files(),
        "python": platform.python_version(),
        "os": platform.platform(),
        "machine": platform.machine(),
        "packages": packages,
        "recorded_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def _summary(output: str) -> str:
    """pytest 마지막 요약 줄 (없으면 마지막 줄)."""
    lines = [line.strip("= ").strip() for line in output.strip().splitlines() if line.strip()]
    for line in reversed(lines):
        if re.search(r"\b(passed|failed|error|skipped|xfailed|deselected|no tests ran)\b", line):
            return line
    return lines[-1] if lines else ""


def cmd_init(args) -> int:
    day = args.date or dt.date.today().strftime("%Y%m%d")
    target = REVIEWS / f"{day}-{args.slug}"
    if target.exists():
        print(f"이미 있습니다: {target.relative_to(ROOT)}")
        return 1
    target.mkdir(parents=True)
    for source in TEMPLATE.iterdir():
        if source.is_file():
            (target / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    (target / "logs").mkdir()
    print(target.relative_to(ROOT).as_posix())
    return 0


def cmd_test(args) -> int:
    bundle = Path(args.bundle).resolve()
    command = [part for part in args.command if part != "--"]
    if not command:
        print("실행할 명령을 -- 뒤에 적으세요.")
        return 2
    env = environment()
    if env["dirty_files"] and not args.allow_dirty:
        print("커밋 안 된 코드 변경이 있어 테스트한 SHA 를 확정할 수 없습니다:", *env["dirty_files"], sep="\n  ")
        return 2
    # 'python' 은 이 스크립트를 실행한 인터프리터(가상환경)로, 나머지는 PATH·상대 경로로 찾는다 (Windows 는 cwd 를 보지 않음).
    executable = (sys.executable if command[0] in ("python", "python3")
                  else shutil.which(command[0]) or shutil.which(str(ROOT / command[0])) or command[0])
    started = time.perf_counter()
    proc = subprocess.run([executable, *command[1:]], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=False)
    seconds = round(time.perf_counter() - started, 1)
    output = redact((proc.stdout or "") + (proc.stderr or ""))
    tests_path = bundle / "tests.json"
    tests = json.loads(tests_path.read_text(encoding="utf-8")) if tests_path.exists() else {"runs": []}
    tests["runs"] = [run for run in tests.get("runs", []) if not run.get("_template")]
    log_name = f"logs/test_{len(tests['runs']) + 1:02d}.txt"
    (bundle / "logs").mkdir(exist_ok=True)
    tail = "\n".join(output.splitlines()[-LOG_TAIL_LINES:])
    (bundle / log_name).write_text(tail + "\n", encoding="utf-8")
    display = " ".join(shlex.quote(part) for part in command)
    tests["runs"].append({
        "name": args.name or display, "command": redact(display), "exit_code": proc.returncode,
        "summary": _summary(output), "seconds": seconds, "commit": env["commit"],
        "dirty": bool(env["dirty_files"]), "log": log_name, "recorded_at": env["recorded_at"],
    })
    tests_path.write_text(json.dumps(tests, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (bundle / "env.json").write_text(json.dumps(env, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[{proc.returncode}] {tests['runs'][-1]['summary']} ({seconds}s) → {log_name}")
    return 0


def check_bundle(bundle: Path) -> list[str]:
    problems: list[str] = []
    rel = bundle.relative_to(ROOT).as_posix() if bundle.is_relative_to(ROOT) else str(bundle)
    for name in REQUIRED_FILES:
        if not (bundle / name).is_file():
            problems.append(f"{rel}: 필수 파일 없음 {name}")
    for path in sorted(p for p in bundle.rglob("*") if p.is_file()):
        name = path.relative_to(bundle).as_posix()
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append(f"{rel}/{name}: 커밋 금지 파일 형식 ({path.suffix})")
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            problems.append(f"{rel}/{name}: 1MB 초과 — 요약해서 넣으세요")
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(text):
                if label == "이메일" and match.group(0) in ALLOWED_EMAILS:
                    continue
                line = text.count("\n", 0, match.start()) + 1
                problems.append(f"{rel}/{name}:{line}: {label} 의심")
                break
    report = bundle / "REPORT.md"
    if report.is_file():
        text = report.read_text(encoding="utf-8")
        headings = {m.group(1).strip() for m in re.finditer(r"^##\s+(?:\d+\.\s*)?(.+?)\s*$", text, re.M)}
        for section in REQUIRED_SECTIONS:
            if section not in headings:
                problems.append(f"{rel}/REPORT.md: 필수 절 없음 '## {section}'")
        if PLACEHOLDER in text:
            problems.append(f"{rel}/REPORT.md: 채우지 않은 자리표시({PLACEHOLDER} …)가 남아 있음")
    for name in ("metrics.json", "tests.json", "env.json"):
        path = bundle / name
        if path.is_file():
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                problems.append(f"{rel}/{name}: JSON 오류 {exc}")
    failures = bundle / "failures.csv"
    if failures.is_file():
        with failures.open(encoding="utf-8-sig", newline="") as fh:
            header = next(csv.reader(fh), [])
        missing = [col for col in FAILURE_COLUMNS if col not in header]
        if missing:
            problems.append(f"{rel}/failures.csv: 열 없음 {missing}")
    problems += _check_tests(bundle, rel)
    return problems


def _check_tests(bundle: Path, rel: str) -> list[str]:
    path = bundle / "tests.json"
    if not path.is_file():
        return []
    try:
        runs = json.loads(path.read_text(encoding="utf-8")).get("runs", [])
    except json.JSONDecodeError:
        return []
    problems = []
    if not runs or any(run.get("_template") for run in runs):
        return [f"{rel}/tests.json: 테스트 실행 기록 없음 (review_bundle.py test 로 기록)"]
    for run in runs:
        for key in ("command", "exit_code", "summary", "commit"):
            if key not in run:
                problems.append(f"{rel}/tests.json: '{run.get('name')}' 에 {key} 없음")
        sha = run.get("commit", "")
        if run.get("dirty"):
            problems.append(f"{rel}/tests.json: '{run.get('name')}' 는 커밋 안 된 변경 위에서 실행됨")
        if sha and _git("cat-file", "-t", sha) == "commit":
            changed = [p for p in _git("diff", "--name-only", sha, "HEAD").splitlines() if not p.startswith(DOC_PATHS)]
            if changed:
                problems.append(f"{rel}/tests.json: 테스트한 {sha[:7]} 이후 코드가 바뀜 → 다시 실행 필요: "
                                + ", ".join(changed[:5]))
        elif sha:
            problems.append(f"{rel}/tests.json: 커밋 {sha[:7]} 을 이 저장소에서 찾을 수 없음")
    return problems


def check_handoff() -> list[str]:
    path = ROOT / "HANDOFF.md"
    if not path.is_file():
        return ["HANDOFF.md 없음"]
    text = path.read_text(encoding="utf-8")
    problems = []
    if not re.search(r"^## 차례: (GPT|Claude)\s*$", text, re.M):
        problems.append("HANDOFF.md: '## 차례: GPT' 또는 '## 차례: Claude' 줄이 없음")
    for label, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            if label == "이메일" and match.group(0) in ALLOWED_EMAILS:
                continue
            problems.append(f"HANDOFF.md:{text.count(chr(10), 0, match.start()) + 1}: {label} 의심")
            break
    return problems


def cmd_check(args) -> int:
    bundles = ([p for p in sorted(REVIEWS.iterdir()) if p.is_dir() and not p.name.startswith("_")]
               if args.all else [Path(b).resolve() for b in args.bundles])
    problems = check_handoff()
    for bundle in bundles:
        problems += check_bundle(bundle)
    for problem in problems:
        print("✗", problem)
    print(f"검수 묶음 {len(bundles)}개 검사: 문제 {len(problems)}건")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="템플릿으로 새 검수 묶음을 만든다")
    p.add_argument("slug")
    p.add_argument("--date")
    p.set_defaults(fn=cmd_init)
    p = sub.add_parser("test", help="명령을 실행해 tests.json·env.json·logs 에 기록한다")
    p.add_argument("bundle")
    p.add_argument("--name")
    p.add_argument("--allow-dirty", action="store_true")
    p.add_argument("command", nargs="*", help="-- 뒤에 실행할 명령")
    p.set_defaults(fn=cmd_test)
    p = sub.add_parser("check", help="필수 항목·비밀값·테스트 SHA 를 검사한다")
    p.add_argument("bundles", nargs="*")
    p.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_check)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
