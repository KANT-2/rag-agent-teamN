#!/usr/bin/env python3
"""Push local results over HTTP. RAG_REMOTE_API_KEY is never printed or put in a URL."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description="로컬 Lab 결과를 HTTP로 원격 실험실에 올립니다.")
    parser.add_argument("--remote", required=True)
    parser.add_argument("--item", action="append", required=True)
    parser.add_argument("--device", default=os.getenv("RAG_REMOTE_DEVICE", "내 컴퓨터"))
    parser.add_argument("--owner", default="local", help="로컬 결과 소유자 (원격 소유자는 API 키 주인)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    from sqlalchemy.exc import NoResultFound
    from app.remote_sync.bundle import export_bundle
    from app.remote_sync.client import RemoteClient
    try:
        remote = RemoteClient(args.remote, os.getenv("RAG_REMOTE_API_KEY", ""))
        with tempfile.TemporaryDirectory(prefix="rag-push-") as directory:
            path = Path(directory) / "bundle.zip"
            manifest = export_bundle(args.item, args.owner, path, args.device)
            check = remote.check(manifest)
            print(json.dumps(check, ensure_ascii=False, indent=2))
            if not check["ok"]:
                return 2
            if not args.dry_run:
                print(json.dumps(remote.upload(path), ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, NoResultFound) as exc:
        key = os.getenv("RAG_REMOTE_API_KEY", "")
        print(str(exc).replace(key, "***") if key else str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
