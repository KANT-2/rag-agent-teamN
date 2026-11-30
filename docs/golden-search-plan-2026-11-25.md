# Golden search improvement experiment — 2026-11-25

## Scope and authorization

This round starts from commit `8e0ccca3ee27ec3ff565774fcfe8a0ba0ead798c` in isolated branch `audit/golden-search-20261125`. Its baseline is the corrected `combined-v2` corpus with the original 30/30 retrieval and 24-record context settings. The earlier depth-100/context-40 experiment is not the baseline.

Only `text-embedding-3-small` requests are authorized. No response, chat, generation, grading, or model-based query rewriting requests may run. Retrieval evaluation must run offline with generation fail-fast guards. The main application, user-table migration, production database, original source archives, fixed gold sets, and existing submissions are outside the write scope. No deployment, Portal submission, or push is planned.

## Fixed inputs and baseline

- Input SHA-256: `9d6e2baec4c931e6bf9be063d4466725aec113ca10d4c3a2faf753836cc08f3b`.
- Index: `idx_4495f37954`; 2,027 embedded child representations; embedding model `text-embedding-3-small`, 1,536 dimensions.
- Dense exact search: top 30. Body BM25: top 30, kiwi_v3, Lucene IDF, k1=1.5, b=0.75, model terms filter-only.
- Fusion: RRF k=60; stage top 40; applicable-model filter retained.
- Postprocessing: MMR lambda=0.85, then parent-page expansion.
- Context: top 24, 30,000-token cap, relevance order, scope-aware deduplication.
- Baseline expected from the previous round: development Hit@5 341/400; MRR@5 0.6594583333333333. This will be replayed rather than assumed.
- Development SHA-256: `912f9cce9c1211b0faa558524bf0f3ce08239cf30244c71e711e57ae8e6045f8`.
- Historical 100-item evaluation SHA-256: `99a660bca564213eb9eda33fc19671259118ac51bcafdb6545326697a76df255`. It has prior exposure and must not be described as a fresh unseen test.

## Five independently evaluated changes

| ID | Single changed mechanism | Parameters fixed before candidate results | Main hypothesis |
|---|---|---|---|
| model_neutral | Remove dynamically detected model codes from normalized query, while retaining raw question and model filter | Empty remainder falls back to original; embedding remains TE3-small/1536 | Function and symptom terms gain weight in dense retrieval |
| page_mmr | Move parent-page expansion before the existing MMR | Same candidates, lambda=0.85, no new retriever | Page-level diversification reduces repeated child influence |
| section_bm25 | Add a separate title/section-path BM25 signal | top 30, RRF weight=0.3; same allowed/model filters | Section specificity helps when body wording differs |
| evidence_supplement | Keep baseline context and append pages from a deeper search | Dense100 + BM25_100; primary top24; max8 added pages; shared30,000-token cap | Recover missing evidence without displacing primary evidence |
| adjacent_sections | Keep baseline context and append qualified neighboring pages as separate source records | Window1; same section; safe matching model scope; primary top24; max8 added pages; shared30,000-token cap | Preserve procedures that continue across physical pages |

The title/path signal is additional independent ranking, not a claim that existing indexed text lacked section paths. Adjacent pages are not merged into one source span. Unknown or conflicting model scope is excluded with a trace reason. No source filename, gold question, gold answer, or source page is encoded into shared operators.

## Development, selection, and final comparison

1. Replay the baseline on development400, diagnostic43, and the two existing Workbench cases. Only these cohorts may guide implementation and selection.
2. Run every independent variant with the same index, query model, gold definitions, and pipeline. Reuse exact query-vector caches when the actual embedding input matches; only changed model-neutral strings may need new embeddings.
3. Compare Hit@5, MRR@5, gold physical-page membership in final context, literal required-evidence units and complete cases, actual context size, and source-level semantic regression checks. Literal matching is a diagnostic proxy and must not be called answer accuracy or a complete semantic correctness score.
4. Choose a ranking variant using development Hit@5, then MRR@5, while investigating any essential-evidence losses. Choose context completion using development/diagnostic essential-evidence gains and preservation of primary context. A combination of the independently evaluated winners may be tested on development before selection.
5. Freeze selected configuration, implementation, corpus/index identity, gold hashes, and query-cache identities before reading or copying the historical100 evaluation content/vectors for this round.
6. Run the final100 comparison for exactly two arms: current-v2 baseline and the development-selected candidate. Do not tune after inspecting final100.
7. Report all five outcomes, including negative or neutral experiments, question-level improvements/regressions, API request counts, and limits. Do not relabel retrieval performance as generated-answer accuracy.

## Evidence and preservation

Store new scripts, operators, tests, manifests, traces, results, and report in this worktree. Keep the previous round's freeze, code, data versions, raw archives, evaluation results, and reproduction package unchanged. New result artifacts must identify their own round and configuration. Any correction required by a test must be recorded before final configuration freeze.

## User constraints added before selection

The user supplied the exact adjustment formula: for T <= M, the adjustment is 5*(1-T/M) only if the base score is at least70 and all response/usage records are complete; otherwise0. For T > M, the adjustment is -15*log2(T/M) regardless of bonus eligibility, with no lower bound. Clip only the final score to[0,100]; round only the displayed result to two decimals.

The official evaluation comprises30 questions per round and2 rounds, hence60 responses. The user described total-token levels of100,000–200,000; these are reference values, not a verified current median. Report sensitivity at M=100,000/150,000/200,000. At those medians, the average input-plus-output allowance is1,666.67/2,500/3,333.33 tokens per response.

The user-provided current team row is DNFLWHGHKDLXLD, base81.08, token adjustment-11.49, final69.59. Inverting the rounded adjustment yields T/M approximately1.70055; a reduction of approximately41.20% would reach the median if all else stayed fixed. These published rounded numbers do not establish an exact T or M. The newly audited production query traces are not proven to be this official submission.

The user requires final answer accuracy around90–95%. No new answer generation is allowed in this round, so that target cannot be measured for a new configuration. Separate answer accuracy, official base score, retrieval ranking, literal evidence coverage, and exact-page availability. Investigate essential evidence regressions before selecting a candidate; do not accept a below90% development literal-complete candidate as the primary recommendation merely for low token cost. Known literal false negatives still require source-level adjudication and must not silently change the fixed benchmark.

## Additional token-control experiment

An opt-in context operator may select actual retrieval-contributing child spans from parent results. Preserve entire stored blocks, exact character/page attribution, model filters, and contributor lineage. Do not generate summaries or cut through table rows. This is an additional constraint experiment, distinct from the original five independent ranking/completion ablations.

After selecting the development ranking arm, compare unchanged page context against contributing-span context with top24 and max_tokens30000. Then vary only its approximate pipeline budget through500,1000,1500,2500. Measure every actual assembled prompt with fixed local tiktoken0.12.0/o200k_base, independently of the pipeline's word/symbol count. A deterministic context replay may reuse frozen full post results; label it as a context experiment and rerun the selected configuration through full retrieval before the final100 comparison.

Cost scenarios use60 responses, separate assumed output costs of128/256/512 tokens and explicit framing assumptions. They are not observed submission totals. Existing saved generation usage may be reported as historical observations, never as a new candidate's usage. A new context or prompt must not be credited with measured answer accuracy without generated responses.

## New trace audit

A read-only snapshot covers the interval(2026-11-25T07:26:49.543215Z,2026-11-25T09:27:35.428098+00:00]. It contains68 traces, including65 query traces for35 unique questions. Those queries began09:02:56–09:12:18UTC, before this new round. Existing question-hash-only exclusions show no overlap with the historical evaluation100. The actual saved answers may be audited without calling any model. New question annotations form a separate35-item diagnostic cohort, not a modification of the fixed400/100 datasets.

## Adaptive development history and final candidate selection

The original five independent ablations were completed on development400, diagnostic43, and Workbench2. They were not five simultaneous production changes. The all-model removal arm improved development ranking but lost evidence in comparison questions. A conservative refinement therefore applies the removal only when detected models and the known model filter are the same single model. The refinement was first checked as a clearly labeled saved-row counterfactual and then replayed through the complete actual pipeline on445 questions. No evaluation100 content was used for that choice.

Contributing-child context compression was rejected after actual context assembly showed losses even with a permissive token cap. The first matching child often omitted a second child or an unretrieved sibling carrying the requested fact. Whole-parent-page context was subsequently tested with only top_k changed to8,12,16,20. The12-page candidate was additionally tested with2 or4 scope-safe neighboring pages and a window2 variant. These are additional development experiments, separate from the original five. Raw literal matches, source-adjudicated alternatives, and genuine missing facts are recorded separately without rewriting the fixed gold data.

Whole-page12 lost direct facts including duplex paper/size conditions and orange packing material. Whole-page16 preserved those development facts but lost the diagnostic address-book200 capacity. Some literal losses at physical page442 were model-header-only gold units with the actual action and explicit model scope present on444/445. Those source adjudications do not silently alter the benchmark. Whole-page20 preserved the reviewed essential facts, although its token reduction is smaller and does not meet the100,000–200,000 reference budget for60 responses.

A single additional local reranker was tested using only the cached cross-encoder/mmarco-mMiniLMv2-L12-H384-v1, with downloads and generation blocked, two CPU threads, and a50-second per-query watchdog. Workbench2 passed. On diagnostic43 it improved Hit@5 from23/33 to27/33 but lost two LAN evidence units by moving their page from rank4 to26, outside context24. The predeclared essential-evidence guard failed. The arm was rejected without running development400 or evaluation100. Its model/cache hashes and diagnostic traces are retained as a separate model experiment. No other reranker will be searched in this round.

On2026-11-25, before the final selected full-pipeline results and before opening evaluation100, the candidate was fixed as single_known_model query policy plus ordinary whole-page top20 context and the original30,000 approximate-token cap. The index, embedding model/dimensions, dense/BM25 retrieval, RRF, MMR, parent expansion, and prompt remain the baseline settings. The final candidate will run development400, diagnostic43, Workbench2, and the new35 trace questions. Any newly observed essential-evidence loss will receive source review before code/config freeze. No further parameter search is planned.

After these checks, a local implementation commit and the exact selected config/input/index/query-cache/source hashes will be frozen before the baseline-versus-selected final100 comparison. The historical100 remains previously exposed, not a new blind test. All generated-answer metrics for the new arms remain unmeasured because the user prohibited new generation calls. Local prompt-content counts and60-response token scenarios are not official submission usage or official score forecasts.
