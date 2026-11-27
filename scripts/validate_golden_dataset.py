#!/usr/bin/env python3
"""Validate a source-grounded Golden Answer JSONL dataset against original PDFs.

This checks schema, required annotations, duplicate IDs/questions, source hashes,
physical page bounds, and literal evidence. It does NOT grade semantic entailment
or answer correctness. Every alternative must have all its all_of anchors plus
at least one any_of anchor (when specified) together on one declared physical
page, in one native-text extraction order. Pages and extraction orders are never
concatenated to manufacture a match.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

import pymupdf
from app.core.files import sha256_file
from app.evaluation.annotations import AnnotatedEvaluationCase
from app.evaluation.dataset import load_dataset_path, verify_source_fingerprints
from app.evaluation.evidence import normalize_anchor_text


def exception_details(exc: Exception) -> dict[str, Any]:
    if hasattr(exc, "errors"):
        return {"exception_type": type(exc).__name__, "details": [
            {"location": list(e.get("loc", ())), "message": e.get("msg"), "type": e.get("type")}
            for e in exc.errors(include_input=False)
        ]}
    return {"exception_type": type(exc).__name__, "message": str(exc)}


def is_nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(normalize_anchor_text(value))


def is_source_name(value: Any) -> bool:
    return isinstance(value, str) and bool(value) and Path(value).name == value and value not in {".", ".."}


def validate(dataset: Path, pdf_dir: Path) -> dict[str, Any]:
    report: dict[str, Any] = {
        "validator": "source_grounded_golden_dataset",
        "validator_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset": str(dataset),
        "pdf_dir": str(pdf_dir),
        "dataset_version": None,
        "dataset_sha256": None,
        "status": "fail",
        "source_hashes": {},
        "source_hash_checks": [],
        "source_fingerprint_verification": "not_completed",
        "source_page_counts": {},
        "referenced_physical_pages": {},
        "duplicates": {"question_ids": [], "normalized_questions": []},
        "missing_anchors": [],
        "alternative_checks": [],
        "errors": [],
        "counts": {},
        "contracts": {
            "physical_pages": "One-based physical PDF pages; printed page labels are not treated as physical offsets.",
            "question_normalization": "Uses app.evaluation.evidence.normalize_anchor_text (NFKC, casefold, whitespace removal and the repository anchor normalization rules).",
            "all_of": "Every all_of anchor must occur on the same declared physical page in the same extraction order.",
            "any_of": "When nonempty, at least one any_of anchor must occur together with all all_of anchors on that page and in that extraction order.",
            "alternatives": "Every declared alternative is independently checked, even if another alternative of the unit passes.",
            "native_text_orders": ["unsorted", "sorted"],
            "matching_policy": "Either native extraction order may establish the complete match; no mixing of pages or extraction orders.",
            "required_annotations": "Each source-grounded Golden Answer requires a nonempty reference answer, rubric, evidence units, gold sources and source fingerprints.",
        },
        "semantic_entailment_validated": False,
        "limitations": [
            "Literal source text and fingerprint checks do not establish that the reference answer is correct.",
            "Model applicability, table row/column binding, numeric units, conditions and exceptions still need independent semantic review.",
            "No OCR or rendered-page inspection is performed; PDF font glyphs or extraction-order differences may require manual review.",
            "A passing result is not official or human approval and does not assess question paraphrase or model-name-only semantic duplicates.",
        ],
    }
    errors: list[dict[str, Any]] = report["errors"]
    def error(code: str, **details: Any) -> None:
        errors.append({"code": code, **details})

    try:
        raw = dataset.read_bytes()
        text = raw.decode("utf-8")
        report["dataset_sha256"] = hashlib.sha256(raw).hexdigest()
    except (OSError, UnicodeError) as exc:
        error("dataset_read_error", **exception_details(exc))
        report["counts"] = {"case_count": 0, "error_count": len(errors)}
        return report
    if not pdf_dir.is_dir():
        error("pdf_directory_missing", path=str(pdf_dir))

    parsed: list[tuple[int, dict[str, Any]]] = []
    cases: list[AnnotatedEvaluationCase] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("Each dataset line must be a JSON object")
        except (json.JSONDecodeError, ValueError) as exc:
            error("jsonl_record_error", line=line_number, **exception_details(exc))
            continue
        parsed.append((line_number, row))
        try:
            cases.append(AnnotatedEvaluationCase.model_validate(row))
        except Exception as exc:
            error("case_schema_error", line=line_number, question_id=row.get("question_id"), **exception_details(exc))
    if not parsed:
        error("empty_dataset")

    id_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    question_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for line_number, row in parsed:
        qid, question = row.get("question_id"), row.get("question")
        if is_nonempty(qid):
            id_groups[qid].append({"line": line_number, "question_id": qid})
        if is_nonempty(question):
            question_groups[normalize_anchor_text(question)].append({"line": line_number, "question_id": qid, "question": question})
    report["duplicates"]["question_ids"] = [{"question_id": qid, "records": group} for qid, group in id_groups.items() if len(group) > 1]
    report["duplicates"]["normalized_questions"] = [{"normalized_question": value, "records": group} for value, group in question_groups.items() if len(group) > 1]
    for kind, groups in report["duplicates"].items():
        if groups:
            error("duplicate_" + kind, group_count=len(groups))
    try:
        loaded, version = load_dataset_path(dataset)
        report["dataset_version"] = version
        cases = loaded
    except Exception as exc:
        error("dataset_loader_error", **exception_details(exc))

    # Source metadata is mandatory even though it is optional in the base schema.
    expected: dict[str, set[str]] = defaultdict(set)
    declared_page_counts: dict[str, set[int]] = defaultdict(set)
    referenced: dict[str, set[int]] = defaultdict(set)
    case_declared_sources: dict[int, set[str]] = {}
    source_metadata_valid = True
    unit_count = alternative_count = all_anchor_count = any_anchor_count = 0
    for case_index, case in enumerate(cases):
        qid = case.question_id
        for field, value in [("question_id", qid), ("question", case.question), ("reference_answer", case.reference_answer)]:
            if not is_nonempty(value):
                error("required_text_missing", question_id=qid, field=field)
        if not case.answer_rubric or any(not is_nonempty(r) for r in case.answer_rubric):
            error("required_answer_rubric_missing_or_blank", question_id=qid)
        if not case.gold_evidence_units:
            error("required_evidence_units_missing", question_id=qid)
        if not case.gold_sources:
            error("required_gold_sources_missing", question_id=qid)
        if not is_source_name(case.gold_source_file) or not case.gold_pdf_pages:
            error("required_primary_source_missing", question_id=qid)
        if not case.source_documents:
            error("required_source_fingerprints_missing", question_id=qid)
            source_metadata_valid = False
        declared: set[str] = set()
        for source_index, source in enumerate(case.source_documents):
            name, digest = source.get("source_file"), source.get("sha256")
            if not is_source_name(name) or not isinstance(digest, str) or re.fullmatch(r"[0-9a-fA-F]{64}", digest) is None:
                error("invalid_source_fingerprint_metadata", question_id=qid, source_index=source_index, source_file=name)
                source_metadata_valid = False
                continue
            declared.add(name)
            expected[name].add(digest)
            if "pdf_pages" in source:
                page_count = source["pdf_pages"]
                if type(page_count) is not int or page_count < 1:
                    error("invalid_source_page_count", question_id=qid, source_file=name, declared_count=page_count)
                    source_metadata_valid = False
                else:
                    declared_page_counts[name].add(page_count)
        case_declared_sources[case_index] = declared
        unit_ids: set[str] = set()
        for unit in case.gold_evidence_units:
            unit_count += 1
            if not is_nonempty(unit.unit_id) or not is_nonempty(unit.description):
                error("required_evidence_unit_text_missing", question_id=qid, unit_id=unit.unit_id)
            if unit.unit_id in unit_ids:
                error("duplicate_evidence_unit_id", question_id=qid, unit_id=unit.unit_id)
            unit_ids.add(unit.unit_id)
            for alt_index, alternative in enumerate(unit.alternatives):
                alternative_count += 1
                all_anchor_count += len(alternative.all_of)
                any_anchor_count += len(alternative.any_of)
                if any(not is_nonempty(a) for a in [*alternative.all_of, *alternative.any_of]):
                    error("normalized_anchor_empty", question_id=qid, unit_id=unit.unit_id, alternative_index=alt_index)

    for name, digests in expected.items():
        if len(digests) != 1:
            error("conflicting_source_fingerprints", source_file=name, expected_sha256=sorted(digests))
            source_metadata_valid = False
    # Always invoke the repository verification helper when metadata is safe.
    # It verifies the original bytes before any anchor acceptance.
    if source_metadata_valid and expected:
        try:
            report["source_hashes"] = verify_source_fingerprints(cases, pdf_dir)
            report["source_fingerprint_verification"] = "passed"
        except Exception as exc:
            error("source_fingerprint_verification_failed", **exception_details(exc))
            report["source_fingerprint_verification"] = "failed"
    else:
        report["source_fingerprint_verification"] = "failed"
        error("source_fingerprint_verification_blocked_by_metadata")

    documents: dict[str, pymupdf.Document] = {}
    normalized_text: dict[tuple[str, int, bool], str] = {}
    try:
        for name in sorted(expected):
            path = pdf_dir / name
            try:
                actual = sha256_file(path)
                report["source_hashes"][name] = actual
                matched = expected[name] == {actual}
                report["source_hash_checks"].append({"source_file": name, "expected_sha256": sorted(expected[name]), "actual_sha256": actual, "matches": matched})
                if not matched:
                    error("source_hash_mismatch", source_file=name)
                doc = pymupdf.open(path)
                documents[name] = doc
                report["source_page_counts"][name] = len(doc)
                if doc.needs_pass:
                    error("pdf_password_required", source_file=name)
                for declared_count in declared_page_counts.get(name, set()):
                    if declared_count != len(doc):
                        error("source_page_count_mismatch", source_file=name, declared_count=declared_count, actual_count=len(doc))
            except Exception as exc:
                error("source_read_error", source_file=name, **exception_details(exc))

        def check_page(name: Any, page: Any, qid: str, location: str, declared: set[str]) -> bool:
            if not is_source_name(name):
                error("invalid_source_name", question_id=qid, location=location, source_file=name)
                return False
            if name not in declared:
                error("referenced_source_has_no_case_fingerprint", question_id=qid, location=location, source_file=name)
            if name not in documents:
                error("referenced_source_unavailable", question_id=qid, location=location, source_file=name)
                return False
            if type(page) is not int or not 1 <= page <= len(documents[name]):
                error("physical_page_out_of_range", question_id=qid, location=location, source_file=name, pdf_page=page, actual_page_count=len(documents[name]))
                return False
            referenced[name].add(page)
            return True

        for case_index, case in enumerate(cases):
            qid, declared = case.question_id, case_declared_sources[case_index]
            for page in (case.gold_pdf_pages or []):
                check_page(case.gold_source_file, page, qid, "gold_pdf_pages", declared)
            for source_index, source in enumerate(case.gold_sources):
                check_page(source.get("source_file"), source.get("pdf_page"), qid, f"gold_sources[{source_index}]", declared)
            for unit in case.gold_evidence_units:
                for alt_index, alternative in enumerate(unit.alternatives):
                    name = alternative.source_file
                    details: dict[str, Any] = {"question_id": qid, "unit_id": unit.unit_id, "alternative_index": alt_index, "source_file": name, "declared_pdf_pages": alternative.pdf_pages, "matched_on": []}
                    page_views: list[dict[str, Any]] = []
                    all_keys = [normalize_anchor_text(a) for a in alternative.all_of]
                    any_keys = [normalize_anchor_text(a) for a in alternative.any_of]
                    for page in dict.fromkeys(alternative.pdf_pages):
                        if not check_page(name, page, qid, f"{unit.unit_id}.alternatives[{alt_index}]", declared):
                            continue
                        for sort in (False, True):
                            cache_key = (name, page, sort)
                            try:
                                if cache_key not in normalized_text:
                                    normalized_text[cache_key] = normalize_anchor_text(documents[name][page - 1].get_text("text", sort=sort))
                                native = normalized_text[cache_key]
                            except Exception as exc:
                                error("native_text_extraction_error", question_id=qid, source_file=name, pdf_page=page, sorted=sort, **exception_details(exc))
                                continue
                            all_missing = [a for a, key in zip(alternative.all_of, all_keys) if not key or key not in native]
                            any_found = [a for a, key in zip(alternative.any_of, any_keys) if key and key in native]
                            matched = not all_missing and (not any_keys or bool(any_found))
                            view = {"pdf_page": page, "text_order": "sorted" if sort else "unsorted", "all_of_missing": all_missing, "any_of_matched": any_found, "any_of_satisfied": not any_keys or bool(any_found)}
                            page_views.append(view)
                            if matched:
                                details["matched_on"].append({"pdf_page": page, "text_order": view["text_order"]})
                    details["matched"] = bool(details["matched_on"])
                    report["alternative_checks"].append(details)
                    if not details["matched"]:
                        report["missing_anchors"].append({**details, "all_of_required": alternative.all_of, "any_of_options": alternative.any_of, "page_views": page_views, "reason": "No single declared physical page and single extraction order contains all all_of anchors plus a required any_of choice."})
                        error("alternative_anchors_not_colocated", question_id=qid, unit_id=unit.unit_id, alternative_index=alt_index, source_file=name, pdf_pages=alternative.pdf_pages)
    finally:
        for doc in documents.values():
            doc.close()

    report["referenced_physical_pages"] = {name: sorted(pages) for name, pages in sorted(referenced.items())}
    checks = report["alternative_checks"]
    report["counts"] = {
        "case_count": len(parsed),
        "schema_valid_cases": len(cases),
        "source_count": len(expected),
        "source_hashes_checked": len(report["source_hash_checks"]),
        "distinct_source_physical_pages": sum(len(pages) for pages in referenced.values()),
        "evidence_units": unit_count,
        "alternatives": alternative_count,
        "alternatives_checked": len(checks),
        "alternatives_passed": sum(c["matched"] for c in checks),
        "alternatives_failed": sum(not c["matched"] for c in checks),
        "all_of_anchors": all_anchor_count,
        "any_of_anchor_options": any_anchor_count,
        "unsorted_passing_alternatives": sum(any(m["text_order"] == "unsorted" for m in c["matched_on"]) for c in checks),
        "sorted_passing_alternatives": sum(any(m["text_order"] == "sorted" for m in c["matched_on"]) for c in checks),
        "duplicate_id_groups": len(report["duplicates"]["question_ids"]),
        "duplicate_normalized_question_groups": len(report["duplicates"]["normalized_questions"]),
        "error_count": len(errors),
    }
    report["status"] = "pass" if not errors else "fail"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", required=True, type=Path, help="Source-grounded Golden Answer JSONL path")
    parser.add_argument("--pdf-dir", required=True, type=Path, help="Directory containing the audited original PDFs")
    parser.add_argument("--output", type=Path, help="Write the complete JSON report here; otherwise print it to stdout")
    args = parser.parse_args(argv)
    dataset, pdf_dir = args.dataset.resolve(), args.pdf_dir.resolve()
    try:
        report = validate(dataset, pdf_dir)
    except Exception as exc:
        report = {"validator": "source_grounded_golden_dataset", "status": "fail", "dataset": str(dataset), "pdf_dir": str(pdf_dir), "dataset_version": None, "source_hashes": {}, "counts": {"error_count": 1}, "errors": [{"code": "unexpected_validation_error", **exception_details(exc)}], "semantic_entailment_validated": False}
    encoded = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output is None:
        sys.stdout.write(encoded)
    else:
        output = args.output.resolve()
        protected = {dataset, Path(__file__).resolve(), *(pdf_dir / name for name in report["source_hashes"])}
        if output in {p.resolve() for p in protected} or (output.is_relative_to(pdf_dir) and output.suffix.casefold() == ".pdf"):
            sys.stderr.write("Refusing to overwrite the dataset, validator, or an original source PDF.\n")
            sys.stdout.write(encoded)
            return 1
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        except OSError as exc:
            sys.stderr.write(f"Cannot write report: {exc}\n")
            return 1
        sys.stdout.write(json.dumps({"status": report["status"], "output": str(output), "dataset_version": report["dataset_version"], "counts": report["counts"], "semantic_entailment_validated": False}, ensure_ascii=False) + "\n")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
