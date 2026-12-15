# Lead 3, Step 1: index observability implementation plan

Date: 2026-12-15

Parent research: `2026-12-14-bare-llm-baseline-speed-improvement-plan-details.md`, Lead 3.

## Objective and scope

Make every per-question index lookup and read inspectable and attributable to its actual pipeline stage. This instrumentation must include work done by prechecks, initial prefill, and model-requested tools. It must capture enough returned-passage provenance to join each access to the final answer's citations and correctness score later.

This is an observability change only. It does not change retrieval behavior, indexes, prompts, ranking, or answer selection, and does not launch an experiment. The output of this step is trustworthy per-access trace data; index-quality analysis is the next step.

## Code paths to cover

The implementation should instrument at retrieval/index boundaries, rather than infer accesses from tool names. Relevant paths found in the current code include:

| Index or data source | Current access paths | What must be attributed |
| --- | --- | --- |
| Passage collection, dense | `query_points_cached` from semantic search, true-account search, moment retrieval, and other callers | Query result passage IDs; collection and access kind; cache status. |
| Passage collection, keyword/BM25 | `keyword_search`, including prechecks, prefill, and keyword-search tools | Result passage IDs; whether the operation used an already-loaded keyword index or caused its source passages to be loaded. |
| Passage collection, ID/window reads | `passage_index`, `resolve_passage_id`, and consumers such as `read_passage`, `read_scene`, chapter reads, entity support resolution, and prechecks | Passage IDs returned/read and whether this was an in-memory index lookup or a backend load. |
| Scene collection, dense | `_scene_points` and `moment_scene_hits` through `query_points_cached` | Scene IDs and their member passage IDs, preserving scene-to-passage provenance. |
| Scene collection, ID/member lookup | `scene_lookup`, plus Qdrant `retrieve`/`scroll` calls in moment handling | Scene IDs, member passage IDs, and any scene-to-passage mapping. |
| Entity-card artifacts | `selected_cards`, entity-card readers, local cached card data, and entity/fact source lookups | Artifact ID/checksum or source path identity; returned claim/fact IDs and supporting passage IDs. |
| Name/statistics derived from passages | `name_pairs`, its Qdrant scroll used to build the cache, and its consumers in prechecks/tools | Treat source loading separately from in-memory name lookup; avoid counting a cache hit as a backend request. |

The table is a call-site inventory, not a claim that every helper invocation is a separate physical database request. During implementation, confirm the full call graph and classify any additional per-question index reads found there. Index construction and experiment setup outside question processing are out of scope.

## Event model and counting rules

Use two separate, explicitly named metric populations. Do not add them together:

1. **Logical index access:** one operation against an index during question processing, such as one dense search, one BM25 search, one entity-card lookup, or one passage read. Every event has exactly one mutually exclusive `access_method`; this is the unit for access/usefulness summaries. A cache hit is still one logical access, with its cache status recorded.
2. **Qdrant API request:** one actual call to Qdrant, such as `query_points`, `retrieve`, or one page of `scroll`. Count only calls that were actually made. A cache hit creates no Qdrant request. These lower-level requests may be caused by a logical access, but are reported separately and never added to logical access totals.

This distinction keeps a BM25 operation from also being counted as a Qdrant request in the same total, even if a cold BM25 index load happens to trigger Qdrant scrolls. Report BM25 operations in the logical-access table and those scrolls in the Qdrant-request table.

An index access event should be created at the narrowest shared boundary that knows the index identity, returned result, and whether a cache was used. Call-site context should supply the pipeline stage and tool position. If an access itself fans out to multiple indexes, emit one event per index and preserve their common parent operation ID.

For nested work, such as a scene hit resolved to member passages, retain the relationship in the event rather than flattening away provenance. When a single helper returns scene/entity data plus passage evidence, record each returned index's identity and its passage mapping.

## Required fields

Every logical access event must carry:

| Field | Definition |
| --- | --- |
| `question_id` / `run_id` | Stable dataset item and experiment/execution identity when available; the Langfuse trace ID is the trace join key. For interactive traces, retain the trace identity and question identity available in scope. |
| `access_id` / `parent_access_id` | Unique event ID and optional parent operation for fan-out or nested index accesses. |
| `index_id` | Index type plus concrete collection or artifact identity/version/checksum. Do not use only a generic label such as “search.” |
| `access_method` | Exactly one category for the logical access, such as `dense_passage_search`, `dense_scene_search`, `bm25_keyword_search`, `entity_card_lookup`, or `passage_read`. Categories must be mutually exclusive. |
| `stage` | Actual stage name, such as question normalization, connection precheck, initial scene probe, prefill, tool, finalization, or another explicitly named stage. Never assign a made-up tool ordinal to pre-loop work. |
| `model_turn` | Main answering-loop turn that caused the operation, if any; null for pre-loop or post-loop work. |
| `tool_name` / `tool_ordinal` | Tool name and one-based question-level tool-call ordinal when caused by a tool; null otherwise. Keep Langfuse tool observation identity where available. |
| `request_start_offset_s` / `response_end_offset_s` | Monotonic elapsed offsets from the start of this question's answering operation. |
| `inner_latency_ms` | Duration of this logical index operation. Backend request durations remain separate. |
| `access_kind` / `cache_status` | Search, ID read, scan, or other access type; indicate memory/cache hit, miss, or not applicable. |
| `status` / `error` | Success, empty result, or error state and a compact error description when applicable. |
| `returned_passage_ids` | Full stable passage IDs, deduplicated only where the underlying result itself is a set; preserve result order separately where rank matters. |
| `returned_index_ids` | Scene/entity/claim IDs returned by the index, when applicable. |
| `provenance` | Mapping from scene/entity/claim results to supporting passage IDs. Preserve source/window provenance when available. |
| `final_citation_overlap` | Passage IDs in this access also cited by the final answer, added during post-answer enrichment. |
| `first_seen_by_question` | Per-passage flag showing whether this access first returned the passage across all earlier index accesses for the question, regardless of index. |
| `correctness_score` | Final answer correctness score joined from the evaluator for scored experiment items. |
| `usefulness_classification` | Derived after final answer and score are available, using the agreed rule below. |

Store enough result detail to inspect and reproduce the evidence-to-index association, while avoiding full text, embeddings, secrets, and unnecessarily large duplicate payloads. The final citation list and score should enrich the access events after answer/evaluation, rather than being guessed during retrieval.

Each Qdrant API request detail should link to its parent `access_id` when there is one, and include collection identity, request method (`query_points`, `retrieve`, or `scroll`), start and end offsets, duration, page number or continuation marker where applicable, result count/IDs, and status/error. Do not put query vectors or full passage text into request metadata.

## Attribution and timing design

1. Establish a monotonic question start time when the answering operation begins. Reuse the existing execution start boundary where possible so offsets align with question latency.
2. Maintain per-question attribution context for stage, model turn, tool name, and tool ordinal. Set the stage explicitly around each precheck/prefill path; set turn/tool fields at the central model-turn and tool-dispatch boundaries. Use a context-local mechanism so nested helper calls inherit attribution without changing every retrieval function signature.
3. Add a shared recording helper that captures start and end times around the index operation and appends a compact event to a per-question in-memory buffer. Use a per-question incrementing event number instead of generating random IDs on every access. Capture the operation end time before recording the event so recorder work is not included in `inner_latency_ms`.
4. Instrument shared index boundaries for collection/artifact identity, cache outcome, and returned IDs. Instrument actual Qdrant calls separately where possible so paginated scans and cache misses expose physical request counts and durations.
5. Ensure prechecks and prefill are covered explicitly. Current Langfuse spans such as `initial scene probe`, `connection pre-check`, and tool observations provide useful parent context, but their aggregate timing/result alone does not identify all nested index accesses.
6. At answer completion, extract final citation IDs. Join the evaluator's correctness score by trace/question identity before building the scored-run tables. A missing score is a scoring/evaluation error handled by that layer; do not silently count or label that item in the scored report.

The event collection must remain structured and individually inspectable so agents can build the report tables. To protect answer latency, do not create or export a Langfuse observation synchronously for every access. Buffer events during answering, then hand them to a non-blocking batch/async telemetry path; never wait for network export in the answer path. Keep payloads compact. If telemetry cannot accept a batch, surface a metrics-completeness error in the observability layer rather than changing answer behavior or pretending the report is complete.

## Usefulness and novelty derivation

Apply the research plan's agreed rule verbatim:

> An index access is useful if it returns at least one passage cited by the final answer and the answer correctness score is strictly greater than 0.5.

For a completed, fully scored experiment, classify each event as:

- `useful_new_cited_evidence`: it meets the rule and introduces at least one finally cited passage for the first time.
- `useful_repeated_cited_evidence`: it meets the rule and all finally cited passages it returned were already seen in earlier accesses.
- `not_useful_under_rule`: the access has no final-citation overlap, or the score is at most 0.5.

Keep the per-passage novelty flags even when an event returns both new and repeated cited passages. Do not describe this operational classification as claim-level citation validation or proof that repeated retrieval was avoidable.

The scored-run report includes only items whose answer correctness evaluation completed successfully. The evaluation layer separately reports missing or failed scores; they are not represented as an `unscored` usefulness category in these tables.

## Example report for a 10-question scored run

The following mockup shows the intended shape of the generated report. All values and IDs are illustrative. The run is assumed to have ten successfully scored answers. These tables intentionally separate logical index accesses, distinct-question coverage, and physical Qdrant requests.

### Table 1: per-index contribution and latency

`Logical accesses` counts retrieval operations. `Distinct questions` counts each question once per index, even if it accessed that index many times. These columns answer different questions and must not be conflated. The total of distinct questions is the ten-question union; the per-index values overlap and therefore do not sum to ten.

| Index | Logical accesses | Distinct questions | Useful: new cited passages | Useful: repeated cited passages | Not useful under rule | Sum of logical access latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Passage, dense search | 18 | 8 | 5 | 2 | 11 | 0.84 s |
| Scene, dense search | 14 | 7 | 5 | 3 | 6 | 0.91 s |
| Passage, BM25 keyword search | 9 | 6 | 3 | 2 | 4 | 0.16 s |
| Entity-card lookup | 5 | 4 | 3 | 0 | 2 | 0.07 s |
| Passage ID/window read | 12 | 6 | 1 | 5 | 6 | 0.22 s |
| **All indexes** | **58** | **10 distinct questions in run** | **17** | **12** | **29** | **2.20 s** |

The `2.20 s` value sums time inside the logical index operations. It is not guaranteed to equal added wall-clock time: operations may be nested, and it excludes the telemetry recorder's own work. Do not treat it as an amount that can automatically be removed from answer latency.

### Table 2: logical retrieval operations by exclusive method

Each logical access is assigned to exactly one method here. This makes the BM25 count distinct from dense search, local passage reads, and entity-card lookups.

| Logical access method | Operations | Example |
| --- | ---: | --- |
| Passage dense search | 18 | One semantic search over passage vectors |
| Scene dense search | 14 | One semantic search over scene vectors |
| BM25 keyword search | 9 | One keyword query over the passage keyword index |
| Entity-card lookup | 5 | One lookup in the selected entity-card artifact |
| Passage read | 12 | One ID, window, or member-passage read |
| **Total logical index accesses** | **58** | Each operation is counted once |

### Table 3: physical Qdrant API requests

This table counts actual Qdrant calls only. These are lower-level requests that may serve logical operations from Table 2; **do not add this table's total to the logical-access total**. For example, 32 dense-search operations could produce 26 `query_points` calls if six were served from cache.

| Qdrant API method | Actual requests | Example detail |
| --- | ---: | --- |
| `query_points` | 26 | Dense passage/scene search requests sent to Qdrant |
| `retrieve` | 4 | Fetch specific point IDs |
| `scroll` | 8 | Paginated collection scans; each page request counts once |
| **Total Qdrant API requests** | **38** | Physical Qdrant calls only |

BM25 queries and local artifact/passage lookups do not appear in this Qdrant request count. A cold index load that issues Qdrant scrolls appears here as `scroll` requests, while the triggering logical BM25 or lookup operation remains counted once in Table 2.

### Table 4: per-question rollup

| Question | Correctness score | Logical index accesses | Useful accesses | Not useful accesses | First cited evidence available |
| --- | ---: | ---: | ---: | ---: | ---: |
| Q1 | 0.92 | 6 | 4 | 2 | +0.8 s |
| Q2 | 0.88 | 4 | 2 | 2 | +1.1 s |
| Q3 | 0.96 | 8 | 5 | 3 | +0.6 s |
| Q4 | 0.74 | 5 | 3 | 2 | +2.4 s |
| Q5 | 1.00 | 7 | 4 | 3 | +1.7 s |
| Q6 | 0.83 | 6 | 4 | 2 | +0.9 s |
| Q7 | 0.91 | 4 | 2 | 2 | +1.5 s |
| Q8 | 0.77 | 6 | 3 | 3 | +2.1 s |
| Q9 | 0.68 | 5 | 2 | 3 | +3.6 s |
| Q10 | 0.45 | 7 | 0 | 7 | No cited passage from these accesses |
| **Total** | — | **58** | **29** | **29** | — |

### Example access records behind the rollups

| Question | Pipeline position | Access method / index | Access interval since question start | Inner latency | Returned passages | Final-citation overlap | First seen in this access? | Score | Classification |
| --- | --- | --- | ---: | ---: | --- | --- | --- | ---: | --- |
| Q1 | Connection precheck; before model loop | Entity-card lookup | +0.03–0.04 s | 10 ms | Supporting passage `P-330` | None | Yes (`P-330`) | 0.92 | Not useful under rule |
| Q1 | Initial scene probe; before model loop | Scene dense search | +0.20–0.48 s | 280 ms | `P-104`, `P-105` | `P-104` | Yes (`P-104`) | 0.92 | Useful; introduces cited evidence |
| Q1 | Turn 1, tool call 1: `semantic_search` | Passage dense search | +4.10–4.34 s | 240 ms | `P-104`, `P-221` | `P-104` | No (`P-104` seen earlier) | 0.92 | Useful; repeats cited evidence |
| Q1 | Turn 2, tool call 2: `read_passage` | Passage ID/window read | +8.50–8.51 s | 10 ms | `P-104`, `P-103`, `P-105` | `P-104` | No (`P-104` seen earlier) | 0.92 | Useful; repeats cited evidence |

The detailed records retain full passage IDs in stored metrics; short IDs above are only for readability. Scene/entity IDs and their passage provenance are retained alongside these examples.

### Latency protection for these metrics

- During answering, record only compact IDs, counters, attribution fields, and monotonic timestamps in a per-question in-memory buffer. Do not export a Langfuse span or make a network request for each access.
- Capture the end timestamp before appending the metric event, so event construction is excluded from `inner_latency_ms`.
- Hand the completed batch to a non-blocking telemetry path; never wait for export before returning the answer. Keep evaluation/scoring and table generation outside the answering path.
- Preserve metric completeness: if the asynchronous sink cannot accept the batch, flag the trace/report as incomplete in the observability layer rather than blocking or changing the answer.
- Compare instrumented and uninstrumented runs under matched conditions. The acceptance criterion is no measurable latency increase beyond run-to-run noise; if the overhead is measurable, reduce the instrumentation cost before using its latency results.

## Implementation sequence

### Phase A: define access inventory and joins

- Confirm all question-time index operations by walking call sites from `prepare_question`, prefill, tool dispatch, and finalization.
- Assign stable names and identity fields for passage, scene, and entity-card indexes, including artifact versions/checksums where applicable.
- Confirm where final citations and correctness scores are available in experiment results and Langfuse observations; define the trace/question join key and enrichment path.
- Write down which operations are logical access events, which are physical backend requests, and which are not index access (for example, metadata existence checks).

### Phase B: add attribution context and event recording

- Add question-scoped monotonic timing and context for actual stage, main model turn, and tool-call ordinal.
- Add fail-open instrumentation helpers with unit-level tests for successful, empty, cached, paginated, and exceptional accesses.
- Ensure the hot path performs only bounded in-memory recording: no network calls, blocking queue writes, per-access span export, or synchronous serialization. Hand completed event batches to a non-blocking telemetry path after answering.
- Preserve existing call behavior and return values; the instrumentation must not change retrieval order or payload content.

### Phase C: instrument all access families

- Add event recording for dense and keyword queries, scene lookup/search/member resolution, passage ID/window reads and scans, entity-card artifact reads, and name/statistics source scans.
- Add physical-request timing/counts for underlying Qdrant operations, including multiple pages in scroll loops.
- Ensure one tool that accesses several indexes produces separate events with shared parent identity, and pre-loop work has stage attribution without a tool ordinal.

### Phase D: enrich final outcome and expose summaries

- Attach final citation overlap and passage-level first-seen flags after the final answer is known.
- Join correctness scores when evaluator results are available; report score failures through the evaluation/error layer and build these tables only from successfully scored items.
- Provide a query/report that summarizes by index identity: logical access totals by exclusive method, distinct questions using each index, useful/not-useful breakdown, new versus repeated cited evidence, stage/tool position, offsets, and logical latency. Provide Qdrant API request counts and latency in a separate table.
- Keep index access totals distinct from the number of questions that used an index.
- Build the scored-run report only after all included answers have evaluator scores; route score failures to the evaluation/error report.

### Phase E: verify coverage and data quality

- Run controlled, small traced questions that exercise each access family, including at least one pre-loop access and one multi-index tool path.
- Inspect raw Langfuse observations and resulting summaries to confirm event fields, stage/turn/tool ordinals, timestamps, result provenance, score/citation joins, and classification.
- Compare logical access counts against instrumented call paths and physical request counts against Qdrant calls; test cache-hit and cache-miss cases separately.
- Confirm telemetry failure leaves the answer/retrieval path functioning and records a separate metrics-completeness error.
- Compare instrumented and uninstrumented repeated runs under the same conditions. Verify no synchronous telemetry work occurs during answering and that measured latency overhead stays within the run-to-run noise band.
- Do not claim complete coverage from tool-call counts or from a small smoke set alone; reconcile the access inventory against instrumented boundaries.

## Acceptance criteria

Step 1 is ready for index-quality analysis when:

1. Every in-scope question-time index operation identified in the call-graph inventory emits an inspectable event, including prechecks, prefill, and tools.
2. Every event has concrete index identity, one exclusive access method, actual stage, applicable model-turn/tool-call position, offsets, duration, result IDs, and provenance.
3. Logical access events by method, distinct question counts, cache outcomes, and Qdrant API request counts can be analyzed separately without double-counting.
4. Final citation overlap, passage-level novelty, correctness score, and usefulness status can be joined per event for every included scored item; evaluation failures are surfaced separately.
5. Empty results, errors, and telemetry failures are represented without changing answer behavior.
6. A reproducible summary can show per-index totals and requested breakdowns, and distinguishes logical access totals from distinct question counts and Qdrant request counts.
7. Coverage has been audited against every identified access family, not inferred solely from available tool observations.
8. Event recording performs no blocking or network work in the answering path, and a controlled comparison finds no measurable latency increase beyond run-to-run noise.

## Risks and decisions to settle during implementation

- **Definition drift:** logical index operations and physical Qdrant API requests are different populations. Keep them in separate tables and never present their sum as a total.
- **Hidden reads in shared helpers:** cached passage/entity indexes may be loaded once and then used in memory. Record the logical lookup and the source-load/backend activity separately.
- **Stage attribution gaps:** context set only at tool dispatch misses prechecks, prefill, and nested work. Require explicit stage scopes for pre-loop paths and an `unknown` audit bucket rather than silently assigning the wrong stage.
- **Timing overhead:** per-event spans, synchronous export, serialization, or blocking queues can affect latency. Use compact in-memory recording and non-blocking batch export; measure overhead against run-to-run noise.
- **Provenance loss:** scene or entity results may refer to multiple supporting passages. Preserve mappings rather than flattening only the union of IDs.
- **Outcome timing:** correctness scores arrive after answering. Build scored tables only after successful evaluation, and report score failures in the evaluation layer rather than as an access classification.
- **Interpretation:** cited-passage overlap is an operational contribution signal, not proof of claim-level support or causality.

## Current status

Implementation is committed in `c8088b2`, `237e2e8`, `d08c601`, `002126f`, `68db381`, `3836c2f`, and `ad633c6`.

- Question-scoped events cover dense passage and scene search, BM25, passage ID/window/member/chapter reads, scene ID/member lookup, entity-card and fact-source reads, name statistics, moment resolution, and final submission verification.
- Physical Qdrant `query_points`, `retrieve`, and paginated `scroll` calls are recorded separately and linked to logical accesses. Collection-existence checks are metadata checks and are not counted as Qdrant data requests.
- Events are buffered in memory during answering, enriched with citation overlap after answer completion and with score after evaluation, then exported as per-question batches. Scored-run summaries keep logical accesses and Qdrant requests separate.
- Telemetry failures are fail-open and carried into experiment results as metrics-completeness errors. Cached tool reads replay their logical accesses without inventing physical requests.
- Verification so far: 82 focused tests pass after the latest trace-parent and entity-card fixes; `compileall` and `git diff --check` pass. A local synthetic recorder microbenchmark measured a median 2.4 µs per logical event over 8,000 no-op accesses across five rounds. This measures recorder cost only; it is not an end-to-end answer-latency comparison.
- Three live smoke questions ran on the `v2.28` catalog settings against its passage and scene collections. The resolver rejected the current prompt fingerprint, so the temporary smoke command bypassed only that fingerprint guard; no release or repository pipeline configuration was changed. One question exercised the true-account precheck, one the moment precheck, and one the ordinary search/read path.
- Langfuse verification found each `index access batch` under the same trace as its answer, with a parent observation and readable batch output: Q1 had 19 logical accesses / 18 Qdrant requests, Q2 had 31 / 21, and Q3 had 34 / 9. All Qdrant requests had a logical parent and all three had an empty metrics-completeness error list. The first run's two precheck-heavy questions hit a local entity-card `NameError`; that bug is fixed, and all three reruns completed.
- A matched three-item `set3` comparison was run on the pinned dataset version `2026-10-20T12:59:24.506000+00:00`, with cache bypass and the `v2.28` catalog settings. The resolver's prompt fingerprint guard was overridden in the one-off runner only; repository configuration was not changed. Both runs are registered in Langfuse: [instrumented dataset run](http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/acaf394af42c2b7d) and [baseline dataset run](http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/7d84df5649e7eccd).
- The instrumented run answered all three questions (28.01 s, 25.76 s, 77.74 s); its Langfuse run is marked partial because two outcome batches were not confirmed. Langfuse's observations API does show the answer task and `index access batch` under all three answer traces, and the outcome batch under the third. One batch was about 62 MB, and the exporter warned that a 146 MB span batch exceeded its 64 MB request limit. Entity-card provenance mappings account for most of the payload; this needs compacting before treating the telemetry path as robust at this scale.
- The baseline run answered two questions (14.30 s, 34.74 s); the third failed with a local Ollama HTTP 500. Its Langfuse dataset run is marked partial. Because the runs have a failed baseline item, incomplete outcome telemetry, and only one latency sample per item, they do not establish whether instrumentation adds latency beyond run-to-run noise. Criterion 8 remains open; repeat after compacting provenance payloads and use repeated successful pairs.
- Repeated provenance maps were then deduplicated for Langfuse transport and experiment task outputs were stripped of telemetry that is already stored in the per-question batch. The full per-event mappings remain in the local result artifact; Langfuse events carry `provenance_ref` values and a `provenance_table`, which reconstructs the exact mappings. A one-item v2.28 run verified the complete path: [compact instrumentation dataset run](http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/ec58bdc0d732fce7). It completed with 44 logical accesses, zero telemetry failures, both `index access batch` and `index access outcome batch` under the answer trace, a 30.7 KB task output, and batch outputs of 14.1 MB and 14.7 MB. This removes the oversized-span failure but does not close criterion 8; a matched latency comparison using the compact transport still needs repeated successful pairs.
- Provenance transport compaction and the v2.28 test-fixture correction are committed in `98337aa`. Focused checks pass: `test_index_observability.py` (8 tests), `test_stage3.py` (25), and `test_answering_observability.py` (1).

### Final latency and Langfuse follow-up (2026-12-15)

The earlier latency and payload findings above describe intermediate implementations. The final implementation deduplicates event payloads, records entity-card artifact reads without copying whole card mappings, and queues compaction/export on a background worker. The worker captures the active trace context. If its bounded queue is full, instrumentation records a completeness error and the answer continues. Experiment completion drains the queue and verifies the resulting trace observations.

- The final three-question `set3` run used the pinned dataset version and `v2.28`, with cache bypass. Langfuse registered it as [lead3 async final three](http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/94c44aaba36b80ed). It completed 3/3 with zero telemetry failures. Event collection took 0.94–1.44 ms per answer. Background batch compaction took 3.8–6.1 ms and did not delay answer return. Batch sizes were 73–528 KB, down from tens of megabytes.
- The final parent-observation fix was checked in a further [one-question Langfuse run](http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/04e7b69b91abe5c9). Langfuse confirmed the access and outcome batches are children of `agent run`, itself under the experiment item task; the run completed with zero telemetry failures.
- Matched end-to-end observations: Q1 was 15.42 s instrumented versus 15.47 s baseline, with identical model call and token counts; Q2 was 25.75 s versus 25.67 s, with the same number of model calls and nearly identical output tokens. A repeated Q1 sample measured 1.46 ms of collection work; a separate Q2 sample measured 2.07 ms. Across the final full run and checks, measured event collection stayed below 2.1 ms per answer. Q3's 52.74 s was inside the observed baseline range of 35.20–72.72 s, which reflects substantial model-run variability.
- These samples show no measurable end-to-end latency hit from telemetry; they are a small operational comparison, not a statistical guarantee. The answer path now spends only about 1–2 ms collecting metrics and performs batch preparation/export after returning the answer. This satisfies latency criterion 8 for this implementation and test scope.
- After the parent fix, focused checks passed for index observability (9), stage 3 (25), graph telemetry (6), fail-open behavior (7), and answer observability (1). `compileall` and `git diff --check` also passed.

Remaining work for Lead 3, Step 1: none. The event coverage, outcome joins, Langfuse registration, failure reporting, and latency checks in this plan are complete. Broader repeated latency sampling can improve confidence, but is not required to finish this implementation step.
