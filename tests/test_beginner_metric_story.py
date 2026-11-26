from pathlib import Path
import subprocess


def test_metric_story_matches_metric_denominator():
    subprocess.run(['node', 'tests/metric_story.cjs'], cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)
