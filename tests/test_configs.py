"""저장소의 설정 파일이 지금 설정 형식으로 읽히고, 예시 파일이 프리셋과 같은지."""
from pathlib import Path

import pytest

from app.config import ROOT, PipelineConfig, baseline_config

CONFIG_FILES = sorted((ROOT / "configs").rglob("*.yaml"))


@pytest.mark.parametrize("path", [p for p in CONFIG_FILES if p.name != "pricing.example.yaml"], ids=lambda p: p.name)
def test_config_file_validates(path: Path):
    PipelineConfig.from_yaml(path)


def test_baseline_file_matches_the_built_in_defaults():
    assert baseline_config().config_hash() == PipelineConfig().config_hash()


def test_example_files_match_the_presets():
    from scripts.export_presets import expected_files

    for path, text in expected_files().items():
        assert path.read_text(encoding="utf-8") == text, f"{path.name}: python -m scripts.export_presets 로 다시 만드세요"
