"""scripts/review/review_bundle.py — 검수 묶음 누락·비밀값 검사."""
from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("review_bundle", ROOT / "scripts" / "review" / "review_bundle.py")
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    target = tmp_path / "20261124-sample"
    shutil.copytree(rb.TEMPLATE, target)
    report = (rb.TEMPLATE / "REPORT.md").read_text(encoding="utf-8")
    filled = "\n".join(line for line in report.splitlines() if "<!-- TODO" not in line or line.startswith("#"))
    (target / "REPORT.md").write_text(filled.replace("<!-- TODO: 제목 -->", "샘플"), encoding="utf-8")
    head = rb._git("rev-parse", "HEAD")
    (target / "tests.json").write_text(json.dumps({"runs": [
        {"name": "pytest", "command": "python -m pytest -q", "exit_code": 0, "summary": "1 passed", "commit": head}
    ]}), encoding="utf-8")
    return target


def test_template_is_complete_and_filled_bundle_passes(bundle: Path):
    problems = [p for p in rb.check_bundle(bundle) if "이후 코드가 바뀜" not in p]
    assert problems == []


def test_unfilled_template_is_rejected(tmp_path: Path):
    target = tmp_path / "raw"
    shutil.copytree(rb.TEMPLATE, target)
    problems = rb.check_bundle(target)
    assert any("자리표시" in p for p in problems)
    assert any("테스트 실행 기록 없음" in p for p in problems)


def test_missing_section_and_file(bundle: Path):
    text = (bundle / "REPORT.md").read_text(encoding="utf-8").replace("## 검증되지 않은 항목", "## 기타")
    (bundle / "REPORT.md").write_text(text, encoding="utf-8")
    (bundle / "env.json").unlink()
    problems = rb.check_bundle(bundle)
    assert any("검증되지 않은 항목" in p for p in problems)
    assert any("env.json" in p for p in problems)


@pytest.mark.parametrize("leak", [
    "OPENAI_API_KEY=" + "sk-" + "proj-abcdefghijklmnopqrstuvwxyz123456",
    "Authorization: Bearer " + "rlab" + "_abcdefghijklmnop1234",
    "작성자 someone@example.com",
    r"C:\Users\someone\secret.txt",
])
def test_secrets_are_detected_and_redacted(bundle: Path, leak: str):
    (bundle / "logs").mkdir(exist_ok=True)
    (bundle / "logs" / "run.txt").write_text(f"ok\n{leak}\n", encoding="utf-8")
    assert any("logs/run.txt:2" in p and "의심" in p for p in rb.check_bundle(bundle))
    redacted = rb.redact(leak)
    assert not any(pattern.search(redacted) for _, pattern in rb.SECRET_PATTERNS)


def test_forbidden_files(bundle: Path):
    (bundle / "page.pdf").write_bytes(b"%PDF-1.7")
    (bundle / "vectors.npy").write_bytes(b"\x93NUMPY")
    problems = rb.check_bundle(bundle)
    assert any("page.pdf" in p for p in problems) and any("vectors.npy" in p for p in problems)


def test_dirty_or_unknown_test_commit(bundle: Path):
    data = {"runs": [{"name": "a", "command": "x", "exit_code": 0, "summary": "s", "commit": "0" * 40},
                     {"name": "b", "command": "x", "exit_code": 0, "summary": "s", "commit": "", "dirty": True}]}
    (bundle / "tests.json").write_text(json.dumps(data), encoding="utf-8")
    problems = rb.check_bundle(bundle)
    assert any("찾을 수 없음" in p for p in problems)
    assert any("커밋 안 된 변경" in p for p in problems)


def test_failures_csv_columns(bundle: Path):
    (bundle / "failures.csv").write_text("id,symptom\nF1,x\n", encoding="utf-8")
    assert any("failures.csv: 열 없음" in p for p in rb.check_bundle(bundle))


def test_pytest_summary_line():
    out = "....\n=== 224 passed, 21 deselected in 75.65s ===\n"
    assert rb._summary(out) == "224 passed, 21 deselected in 75.65s"


def test_test_command_records_run(tmp_path: Path, monkeypatch):
    target = tmp_path / "bundle"
    shutil.copytree(rb.TEMPLATE, target)
    monkeypatch.setattr(rb, "environment", lambda: {"commit": "abc", "dirty_files": [], "recorded_at": "t"})
    assert rb.main(["test", str(target), "--name", "버전", "--", "python", "-c", "print('3 passed in 0.1s')"]) == 0
    run = json.loads((target / "tests.json").read_text(encoding="utf-8"))["runs"][0]
    assert run["name"] == "버전" and run["exit_code"] == 0 and run["summary"] == "3 passed in 0.1s"
    assert run["commit"] == "abc" and (target / run["log"]).is_file()


def test_dirty_files_keep_the_first_path_character(monkeypatch):
    class Done:
        stdout = b" M docs/reviews/x/REPORT.md\0 M app/main.py\0?? new.py\0"
    monkeypatch.setattr(rb.subprocess, "run", lambda *a, **k: Done())
    assert rb._dirty_files() == ["app/main.py", "new.py"]
