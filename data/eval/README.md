# Original-source regression audit (2026-11-24)

`audit_20261124.jsonl` contains the 41 unique questions selected from responses
tagged `insufficient_evidence`: 29 have a full answer in the original PDFs,
10 were not found in the four-PDF corpus, one has only partial source evidence
(Chrome OS support, without a Chromebook setup procedure), and one has a false
premise (DCP-T730DW's supposed multi-purpose tray).

`audit_controls_20261124.jsonl` adds two existing successful responses whose
expected facts were checked in the original manuals. The ten true-absence
cases in the audit are negative controls. Neither set is a random holdout or
an official competition gold set. Do not report the selected cohort's refusal
share as overall accuracy or an overall false-refusal rate.

Each record preserves source filenames, 1-based PDF pages, printed pages,
auditor annotations, model conditions, an answer rubric, historical trace IDs,
and hashes of all four source PDFs. The annotations were produced with text
and rendered-page review; they are marked AI-assisted, not human-approved.
Fresh experiments check these source hashes before running. A changed PDF
requires re-reviewing the evidence. Saved-run replay can verify the currently
available originals with `--source-dir data/pdfs`.

## Evidence units

Every `gold_evidence_unit` is a required answer facet. Any one of its
`alternatives` can provide that facet. An alternative matches only inside one
record from the specified file/page, with every `all_of` literal present and,
when supplied, at least one `any_of` literal. Unicode/whitespace/Markdown pipe
normalization preserves meaningful symbols such as `*51` and `#51`.

This measures necessary text surviving the pipeline. It does **not** prove
entailment, numeric/table-row association, model applicability, or answer
correctness. `required_models`, source annotations and `answer_rubric` are for
the final semantic review. The original full page is allowed to satisfy a
presence check; retrieval and final-context records are measured separately.

Absence cases have no positive gold pages/units: nearby specification pages
are review notes, not pretend answers. Partial-source and false-premise cases
are separate from fully answerable questions. Case 18's historical response
was partially correct, followed by a partial abstention.

## Metrics and compatibility

Legacy `hit@K`, `recall@K`, `mrr@K` and `ndcg@5` fields remain available.
The old `ndcg@5` mixes chunk gains with page IDCG and is explicitly listed in
`legacy_metrics`; do not use it to compare chunk sizes. Use `page_ndcg@5` for
DCG and IDCG both computed on a deduplicated page ranking. Use final-context
evidence-unit recall/completeness to detect missing answer spans within a hit
page. Anchor completeness remains a diagnostic, not an accuracy judgement.

Existing latency/retrieval fields describe successful requests. New
`*_all_attempts` fields count failed requests too; always inspect `error_rate`
and the accompanying denominators. A failed request cannot improve these
all-attempt retrieval or latency metrics.

`abstention_on_answerable_rate` observes a declaration on a full-answer
question. `false_abstention_rate`, `correct_abstention_rate` and
`partial_answer_rate` use explicit `response_judgement` values (`answered`,
`partial`, `abstained`), because an abstention phrase alone cannot distinguish
a correct partial answer from complete refusal. Without review these rates
are null, not fabricated. Answer accuracy still uses `answer_correct` review.
Known `model_mismatch` outcomes are included in unsupported-answer counts.

## Read-only evaluation of saved runs

```bash
RAG_SKIP_DOTENV=1 .venv/bin/python -m app.evaluation.replay \
  --db artifacts/prod-20261123-7a5df82/lab.sqlite3 \
  --dataset data/eval/audit_20261124.jsonl \
  --config-hash b21abc7ae76f --latest-per-question \
  --output /tmp/audit-baseline.json
```

This opens SQLite in read-only/query-only mode, does not call providers and
does not change saved runs. It includes successful/error/abstaining outcomes
for matching questions, reports missing questions and separate configuration
summaries. Omit `--latest-per-question` to retain repeated executions. Omit
the config filter only when the per-config summaries are retained; historical
and current runs are not interchangeable measurements.

Optional `--judgements /tmp/reviews.json` reads a map keyed by run ID, e.g.
`{"run_...":{"answer_correct":true,"response_judgement":"partial"}}`.
Reviews affect only the output report; the source database remains unchanged.

For fresh retrieval-only experiments use the existing experiment runner with
`--no-cache` and the audit dataset. It now builds final context even when
generation is disabled. Measure warm-model/cache-disabled runs separately
from cache hits and process startup. Paid generation is an independent step.
