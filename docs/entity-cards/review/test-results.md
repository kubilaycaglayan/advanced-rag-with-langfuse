# Phase 1 offline verification

Date: 2026-12-07. No real model/provider calls, sample indexing, baseline inference or full rebuilds.

## Results

| Check | Result |
|---|---|
| New entity-card suite (`tests/test_entity_cards_v1.py`) | **63 passed** (host, with network forbidden) |
| Complete suite in isolated Python 3.12 app container | **316 passed, 6 failed; 169 subtests passed** |
| Untouched HEAD checkout, same isolated image/dependencies and network guard | **253 passed, the same 6 failed; 169 subtests passed** |
| New regressions relative to untouched checkout | **None in this test run** |
| JavaScript syntax (`node --check …/entity-cards.js`) | Passed |
| Python compile checks | Passed |
| Compose configuration (`docker compose config --quiet`) | Passed |
| Whitespace/conflict check (`git diff --check`) | Passed |
| Review patch (`git apply --check` against untouched checkout) | Passed |
| Protected data checksums | **8/8 unchanged** |
| Legacy prompt/catalog reference fingerprints | **3/3 unchanged** |

The complete suite is **not green**. These exact failures also occur on the unchanged baseline:

1. `test_agent_graph.py::AgentGraph::test_reference_matches_compiled_nodes_edges_and_catalog_signature`
2. `test_factory_scoring_rubric.py::FactoryRubric::test_every_other_question_and_global_scoring_configuration_is_unchanged`
3. `test_pipelines.py::SupportedCatalog::test_current_release_is_the_only_catalog_entry`
4. `test_quality_evaluator_corpora.py::QualityCorpusTests::test_millennium_retains_existing_configuration`
5. `test_settings_definitions.py::SettingsDefinitions::test_generated_document_matches_and_override_example_is_explicit`
6. `test_stage3.py::Stage3Checks::test_item_and_telemetry_failures_are_reported_separately`

They include moved/missing reference-document expectations, existing evaluator/rubric expectations,
the stale assertion that v2.19 is the only released catalog entry, and a mocked collection identity
mismatch. They were not changed to make this task look green.

## Execution conditions

Repository commands ran from the root. Containers were separate `compose run --no-deps --rm -T`
processes with the worktree and Git executable mounted and the mandated safe-directory variables.
No live service was restarted or modified. The final run also used a temporary experiment-data
root. Tests that exercise job storage use temporary fixture databases, never the live queue.

All regression runs patched `socket.socket.connect` to reject outbound connections, with
`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, and Langfuse disabled. All extraction/provider
routes, source readers requiring services, and evaluation dispatches in the new suite are mocked.
Test-only `pytest==9.0.2` and `jsonschema==4.26.0` and their dependencies were installed into a
temporary mounted directory for the one-off image; no model weights were downloaded. The host
lacked LangGraph, so the complete suite used the existing app image. Host preparation reports
capture their own dependency versions; final comparison identities must be prepared in the same
pinned app runtime for every model (the image pins requests 2.32.5).

The baseline was produced by `git archive HEAD` into a temporary checkout, with the unchanged
corpus mounted read-only. It reproduced all six remaining failures. Full test logs were inspected;
no real extraction, sample acceptance, latency benchmark or answering/evaluator run occurred.

## Coverage and interpretation limits

Synthetic tests cover: final-window-member ownership support; separate context; multi-passage
and pronoun support; conflicting shares; employer/time differences; direct age/language properties;
fixed Other; name class versus usage; adopted aliases and allegations; ambiguous references;
forged sender versus actual authorship; qualified parents; exact deduplication/evidence accumulation;
identity corrections and redirected links; invalid quotations/offsets/source IDs; incomplete,
truncated, duplicate-key and non-finite JSON; bounded retries/reservations/resume/orphan publication;
all four model routes; missing/incompatible/corrupt artifacts; shared reader/tool selection;
independent scene identity; answer-cache/trace identity; cold/warm evaluation dispatch isolation;
paragraph ranges; topic/UI payloads; and generated review-contract consistency.

These fixtures are hand-authored test expectations, not human-reviewed real model output.
Passing them does not establish semantic accuracy, extraction coverage, model capacity, provider
readiness or query quality on the corpus. No real p50/p95 or speedup is reported. Human corpus
sample review and baseline-dependent numeric gates are mandatory Phase 2 work.
