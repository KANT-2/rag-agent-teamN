"""configs/examples/*.yaml 을 프리셋(app/pipeline/presets.py)에서 다시 만든다.

    python -m scripts.export_presets          # 파일을 고쳐 쓴다
    python -m scripts.export_presets --check  # 파일이 프리셋과 같은지만 확인 (테스트가 쓴다)

프리셋을 바꿨으면 이 스크립트를 돌려 예시 파일도 같이 고친다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from app.config import ROOT, PipelineConfig, baseline_config
from app.pipeline.presets import PRESETS, presets

EXAMPLES = ROOT / "configs" / "examples"


class _Dumper(yaml.SafeDumper):
    """줄바꿈이 든 문자열(구분자 "\\n\\n" 등)을 한 줄 큰따옴표로 쓴다."""


def _str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = '"' if "\n" in value or value != value.strip() else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str)


def render(preset: dict) -> str:
    cfg = PipelineConfig.model_validate({**preset["config"], "name": preset["id"]})
    body = yaml.dump(cfg.model_dump(exclude_defaults=True), Dumper=_Dumper, allow_unicode=True, sort_keys=False,
                     width=float("inf"))
    return (f"# {preset['label']}: {preset['description']}\n"
            "# 웹의 '구조 프리셋'과 같은 구성입니다 (scripts/export_presets.py 로 만든 파일 — 직접 고치지 마세요).\n"
            f"#   python -m scripts.run_experiment --config configs/examples/{preset['id']}.yaml --dataset smoke --name …\n"
            f"{body}")


def expected_files() -> dict[Path, str]:
    return {EXAMPLES / f"{p['id']}.yaml": render(p) for p in presets(baseline_config()) if p["id"] != "flat"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    files = expected_files()
    if a.check:
        stale = [path.name for path, text in files.items() if not path.exists() or path.read_text("utf-8") != text]
        if stale:
            sys.exit(f"프리셋과 다른 예시 파일: {', '.join(stale)} — python -m scripts.export_presets 로 다시 만드세요")
        return
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    for path, text in files.items():
        path.write_text(text, encoding="utf-8")
        print("wrote", path.relative_to(ROOT))
    assert {p[0] for p in PRESETS} - {"flat"} == {path.stem for path in files}


if __name__ == "__main__":
    main()
