#!/usr/bin/env python3
"""Produce a new external parsing input from reviewed corrections and source checks.

Example:
  .venv/bin/python scripts/reconcile_external_parsing.py --input external.json \
    --pdf-dir data/pdfs --corrections reviewed-corrections.json \
    --scope-policy explicit --output new-input.json --report new-report.json

No database/index is mutated and no model API is called. Output paths must be new.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.operators._external_corrections import apply_verified_corrections
from app.operators._external_repair import repair_manual_content
from app.operators.document_stream_ops import DocumentStreamParams, scope_detector


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--pdf-dir", type=Path, required=True)
    parser.add_argument("--corrections", type=Path, action="append", default=[])
    parser.add_argument("--scope-policy", choices=["explicit", "brother_models_v1", "pattern"], default="explicit")
    parser.add_argument("--scope-pattern")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.report.exists() or args.output.resolve() == args.report.resolve():
        parser.error("Output and report must be distinct new paths")
    policy = DocumentStreamParams(scope_policy=args.scope_policy, scope_pattern=args.scope_pattern)
    content = args.input.read_text()
    corrections = []
    for path in args.corrections:
        content, report = apply_verified_corrections(content, json.loads(path.read_text()), args.pdf_dir)
        corrections.append({"manifest": str(path), **report})
    content, report = repair_manual_content(content, args.pdf_dir,
        scope_detector=scope_detector(policy.scope_policy, policy.scope_pattern))
    report["verified_corrections"] = corrections
    report["scope_policy"] = policy.model_dump()
    # Both results are fully prepared before any destination is created.
    with args.output.open("x") as stream:
        stream.write(content + "\n")
    with args.report.open("x") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({"manual_pages": report["manual_pages"],
                      "section_paths_repaired": len(report["section_paths_repaired"]),
                      "headers_restored": len(report["model_headers_restored"]),
                      "review_items": len(report["model_scope_review"]),
                      "body_replacements": report["external_body_replacements"]}))


if __name__ == "__main__":
    main()
