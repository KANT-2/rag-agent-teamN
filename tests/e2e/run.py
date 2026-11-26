"""Run the complete browser suite against fresh PDFs, DB, API and worker.

Usage: .venv/bin/python tests/e2e/run.py [--google] [--only NAME]
E2E_OUTPUT sets a persistent artifact directory; defaults to .uitest/e2e-<time>.
PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH optionally uses an existing browser.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["RAG_SKIP_DOTENV"] = "1"
spec = importlib.util.spec_from_file_location("e2e_fixtures", ROOT / "tests/conftest.py")
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
scratch = Path(os.environ.get("E2E_OUTPUT", ROOT / ".uitest" / f"e2e-{time.time_ns()}" )).resolve()
reuse = os.environ.get("E2E_REUSE")
if reuse:
    previous = Path(reuse).resolve()
    if ROOT / ".uitest" not in previous.parents or not (previous / "state.json").is_file():
        raise ValueError("E2E_REUSE must point to a completed local E2E fixture with state.json")
    scratch.mkdir(parents=True)
    for name in ("data", "artifacts"):
        shutil.copytree(previous / name, scratch / name)
    for name in ("config.json", "state.json"):
        shutil.copy2(previous / name, scratch / name)
else:
    scratch.mkdir(parents=True)
(scratch / "data/pdfs").mkdir(parents=True, exist_ok=True)
(scratch / "data/eval").mkdir(exist_ok=True)
for name in ("sample_manual.pdf", "second_manual.pdf"):
    if reuse:
        continue
    fixtures.make_sample_pdf(scratch / "data/pdfs" / name)
    import pymupdf
    pdf = pymupdf.open(scratch / "data/pdfs" / name)
    pdf[1].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(40, 300, 200, 320), "page": 2})
    pixel = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), False)
    pixel.clear_with(180)
    pdf[1].insert_image(pymupdf.Rect(50, 350, 150, 450), pixmap=pixel)
    for y in (510,540,570): pdf[1].draw_line((40,y),(440,y))
    for x in (40,240,440): pdf[1].draw_line((x,510),(x,570))
    pdf[1].insert_text((50,530),"Printer part");pdf[1].insert_text((250,530),"Count")
    pdf[1].insert_text((50,560),"Toner");pdf[1].insert_text((250,560),"1")
    for i in range(7):
        pdf[1].insert_text((40,610+i*22),f"Printer step {i+1}: open the printer cover and check paper or toner.",fontsize=9)
    pdf.saveIncr()
    pdf.close()
(scratch / "data/eval/smoke.jsonl").write_text("".join(json.dumps({
    "question_id": f"e2e-{i}", "question": q, "gold_source_file": "sample_manual.pdf",
    "gold_pdf_pages": [2], "origin": "smoke",
}, ensure_ascii=False) + "\n" for i, q in enumerate(("용지 걸림", "TS-05 오류 해결"))), encoding="utf8")
(scratch / "data/eval/pagination.jsonl").write_text("".join(json.dumps({
    "question_id": f"page-{i}", "question": f"용지 걸림 해결 {i}", "gold_source_file": "sample_manual.pdf",
    "gold_pdf_pages": [2], "origin": "smoke",
}, ensure_ascii=False) + "\n" for i in range(105)), encoding="utf8")
(scratch / "config.json").write_text(json.dumps(fixtures.TEST_CONFIG))
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
env = {**os.environ, "RAG_SKIP_DOTENV": "1", "GOOGLE_OAUTH_ENABLED": "0",
       "RAG_DATA_DIR": str(scratch / "data"), "RAG_ARTIFACT_DIR": str(scratch / "artifacts"),
       "RAG_DB_PATH": str(scratch / "artifacts/lab.sqlite3"), "QDRANT_URL": "",
       "OPENAI_API_KEY": "", "OPENAI_MODEL": "", "OPENAI_BASE_URL": "https://api.openai.com/v1",
       "RAG_GRADING_OPENAI_API_KEY": "", "RAG_SUBMISSION_BASE_URL": "https://e2e-agent.example.net",
       "RAG_MCP_PUBLIC_URL": "https://e2e-mcp.example.net", "GIT_COMMIT_SHA": "a" * 40,
       "E2E_DIR": str(scratch), "E2E_URL": f"http://127.0.0.1:{port}",
       "E2E_GOOGLE": "1" if "--google" in sys.argv else "0"}
print(f"E2E artifacts: {scratch}", flush=True)
subprocess.run(["node", "tests/e2e/instrument.cjs"], cwd=ROOT, env=env, check=True)
with (scratch / "server.log").open("w") as log:
    server = subprocess.Popen([str(ROOT / ".venv/bin/python"), "-m", "uvicorn", "server:app",
                               "--app-dir", "tests/e2e", "--host", "127.0.0.1", "--port", str(port)],
                              cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(150):
            if server.poll() is not None:
                raise RuntimeError((scratch / "server.log").read_text())
            try:
                urllib.request.urlopen(env["E2E_URL"] + "/api/session", timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("E2E server did not start")
        try:
            subprocess.run(["node", "tests/e2e/full.cjs", *sys.argv[1:]], cwd=ROOT, env=env, check=True)
        finally:
            subprocess.run(["node", "tests/e2e/report.cjs", str(scratch)], cwd=ROOT, env=env, check=True)
    finally:
        server.terminate()
        server.wait(timeout=15)
