from pathlib import Path
import subprocess


def test_default_queue_orchestration():
    subprocess.run(['node', 'tests/default_run.cjs'], cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)
