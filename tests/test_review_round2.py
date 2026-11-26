from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
def test_abandoned_response_waits_preserve_failures_and_runner_summary():
    subprocess.run(['node','tests/response_waits.cjs'],cwd=ROOT,check=True)

def test_read_only_map_has_no_runnable_station_or_legend():
    subprocess.run(['node','tests/work_map_review.cjs'],cwd=ROOT,check=True)
