"""인덱스 빌드 (UI 없이 실행).

    python -m scripts.build_index --config configs/baseline.yaml --user alice
"""
from __future__ import annotations

import argparse

from app.config import PipelineConfig
from app.pipeline.offline import build_index


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/baseline.yaml")
    ap.add_argument("--user", default="cli")
    a = ap.parse_args()
    cfg = PipelineConfig.from_yaml(a.config)
    iv = build_index(cfg, a.user, progress=lambda m: print("·", m, flush=True))
    print(f"index_version={iv.index_version} chunks={iv.chunk_count} dim={iv.embedding_dim} trace={iv.trace_id}")


if __name__ == "__main__":
    main()
