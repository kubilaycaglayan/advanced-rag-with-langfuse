# Entity-card indexing model comparison

Status: Phase 1 code/prompt preparation is ready for review; see [`../phase-1-review.md`](../phase-1-review.md). No real entity inference, sample indexing, provider checks, or pipeline experiments have run. Test-only Python dependencies were installed in a temporary directory for isolated container tests; no model downloads occurred.

## Two phases and review checkpoint

**Phase 1 — prepare the pipeline.** Implement the entity-card design in `../plan.md`, including its replacement extraction prompt, versioned structured schema, evidence verification, conservative identity/claim merging, precomputed topic views, answering tools and visualization. Also implement the independent model configuration, provider adapters, artifact selection, provenance/cache isolation, commands and offline tests listed below. Prepare the effective replacement prompt and schema for review, including corpus-profile overrides. Keep the existing index available. Do not perform real extraction, sample indexing, provider inference checks, or pipeline evaluations in this phase.

At the end of Phase 1, stop and present the exact effective prompt, schema/examples, code diff, configuration changes, offline test results, and proposed Phase 2 commands. Explain any prompt differences from the current baseline. The user will review the prompt and code changes before authorizing Phase 2. Freeze the reviewed prompt/schema and code revision for all four models; do not assume approval from completion of Phase 1.

**Phase 2 — re-index and compare.** Only after the user's review and explicit go-ahead, perform provider checks, baseline evaluation, isolated sample extraction/review, separate full entity-card builds, and sequential pipeline evaluations as described below. Retain the current index throughout. Sample indexing is part of Phase 2 and must not precede the review checkpoint.

The phase boundary remains unchanged. The Phase 1 implementation and offline tests are now submitted at the review checkpoint; this is not Phase 2 authorization.

`matrix.json` records the four variants, local Ollama digests, isolated output namespaces, and checksums of existing card snapshots/cache and pipeline files. All four requested Ollama tags were present on 2026-12-07. Availability checks used only `/api/tags`.

## Controlled experiment

Build separate entity-card indexes with gemma4:26b, qwen3.6:35b, qwen3:8b, and qwen4:35b-a3b, in that order. Preserve the existing index as an additional baseline. Re-extract Gemma into its own namespace rather than treating the old index as the new Gemma run.

Use Millennium and pin released pipeline v2.19 for the first comparison. Hold its answering model/provider, prompts, retrieval settings, scene index, passage collection, corpus contents and evaluator fixed. Default evaluation set: set3; pin the exact dataset version and item IDs before execution. Record the resolved answering settings in the comparison manifest. Additional datasets can follow using the same pinned versions for every variant.

All four new indexes will use the same reviewed replacement prompt, schema and implementation from `../plan.md`. The existing prompt is insufficient for that design and will not be used for new comparison indexes. Differences among the four new variants isolate extraction-model effects; differences against the retained legacy index include both the redesign and model effects and must be reported as such. No run is authorized by this update.

## Isolation and preservation

- Keep every existing snapshot, extraction cache, passage collection and scene index. The protected-file inventory includes all current snapshots, including the visualization default `millennium_books_6ceed065d4141e932cac_entities_068793a427c6.json`. This is the visualization default, not proof that it is the answering pipeline's selected snapshot.
- Before execution, resolve v2.19's exact passage collection and scene/card paths, record their identities and checksums, and confirm readiness read-only. Never derive the active answering snapshot from the visualization default.
- Each variant owns its raw responses, extraction cache, merged cards, immutable artifact manifest, sample review, and evaluation results beneath its matrix namespace. Existing caches must not seed the fresh Gemma comparison.
- Share the frozen passage/scene indexes read-only. Do not call the general `build_index` entry point: it also builds scenes. Build only entity cards from the pinned passage collection.
- Do not change `.env`, catalog defaults, production selection, or the live app container. Run one variant at a time in one-off containers. Selecting a variant must not rename/copy it over the current snapshot.
- Recheck protected checksums after preparation and after each later build/test. Inventory source and scene identities before running; file checksums alone do not protect Qdrant state.

## Phase 1 implementation

The matrix is a preparation contract, not settings accepted by today's experiment CLI.

1. Add an independent entity-extraction model/provider configuration. Today extraction calls Ollama directly and uses `scene_summary_model`; the pipeline resolver does not accept that model as a normal experiment override. Changing it would also change scene selection. Keep scene configuration fixed.
2. Support all four Ollama extraction models with the same JSON contract and supported generation controls. Record exact model digests, settings, token budgets, usage and request/response metadata. Keep failures explicit, with no model fallback.
3. Include provider, exact model identity/digest, effective prompt, source/window content, extraction settings, schema and merge version in artifact/cache identity. Namespace per-variant caches separately; retain raw responses and incomplete/failed records. Do not silently accept truncation or malformed JSON as an empty successful window.
4. Add an explicit immutable entity-artifact selector shared by all answering tools/prechecks and provenance lookup. Validate collection, corpus and source compatibility before loading. Selecting a missing artifact must fail rather than build it. Keep legacy selection unchanged when no override is supplied.
5. Include selected entity-artifact identity in resolved execution/answer-cache identity, experiment metadata and traces. A filename or environment change alone must not reuse another variant's answers. Use bypassed answer caches for the comparison.
6. Add separate, explicit build and evaluate commands. Preparation/validation must be inference-free and must not enqueue experiments. Build requires a variant; evaluate requires a completed compatible artifact and uses the frozen pipeline. No automatic build when evaluating, no automatic next-variant execution, and no promotion.
7. Verify with mocked provider calls and synthetic fixtures: all four model routes, legacy fallback, independent scene identity, distinct cache identities, exact selected artifact throughout tools, malformed/truncated responses, missing/incompatible artifacts, and protected-baseline preservation. No real model calls in preparation tests.

Existing relevant entry points: `app/indexing/entities.py`, `app/indexing/scenes.py`, `app/pipelines/config.py`, `app/pipelines/resolver.py`, `app/answering/cache_identity.py`, `app/agent/prechecks.py`, `app/agent/tools/`, and `app/retrieval/entities.py`. Provenance currently scans a cache by fact text; its cache path must follow the selected variant for legacy artifacts only. New artifacts must use persisted claim/evidence IDs and source spans rather than reconstructing provenance by fact text.

## Decisions for the remaining gaps

### Index selection and artifact contract

Use one experiment/pipeline override, `entity_index`, containing an immutable artifact ID. Omission retains existing legacy behavior. The selector resolves through a corpus-scoped registry; reject arbitrary paths, unknown IDs, incomplete artifacts, checksum failures and incompatible corpus/passage/schema identities. Selection never triggers indexing. All tools, prechecks, visualization inspection and provenance readers resolve through the same loader; include artifact ID and manifest checksum in cache keys and traces. Rollback means omitting the override, with no file replacement.

Each variant namespace contains `builds/<build-id>/` with `manifest.json`, `raw.jsonl`, `windows.jsonl`, `entities.json`, `relationships.json`, `claims.json`, `evidence.json`, and `views.json`. Build identity covers the source/window inventory, provider/model identity, prompt/schema, extraction/verification/merge settings and code fingerprints. The manifest records each output checksum and counts. Working checkpoints remain mutable until completion; publish a complete manifest and registry entry atomically only after validation. Never overwrite a completed build. Shared source collections remain read-only.

### Prompt, schema and verification

Phase 1 finalizes the versioned field-level schema and examples required by `../plan.md`, with separate entity classes, name usage and impersonation; atomic direct properties and relationships; time, uncertainty, negation and attribution; unresolved references; fixed topics plus Other; support spans distinct from context; stable IDs and merge/correction policy. Repeat the critical attribution check in the effective prompt. Keep raw output separate from accepted records. Use the single-call extraction and validation policy in `../plan.md`: the extraction model assesses support and attribution in its extraction response; code validates schema, source IDs, quotations and offsets. Keep deterministic validation, extraction-assessed support and manual review statuses distinct. Passing source checks does not prove interpretation correct. Preserve uncertainty and unresolved references. Do not add a separate model verifier or model adjudication stage. Evaluate semantic correctness and coverage through the frozen manually reviewed sample. The extraction comparison uses only the four listed local models.

Use six-passage nonoverlapping windows initially. The old 1,500-token output cap is provisional and unsuitable to assume sufficient for richer output. During Phase 1, choose and document a shared output budget from representative schema fixtures and provider constraints; Phase 2 samples verify coverage/truncation. Budget or prompt changes after sampling invalidate comparability: version the contract and repeat samples for all variants. No model-specific prompt tuning within the comparison.

### Failure handling and resume

Checkpoint by immutable window identity after each validated response. Allow at most three attempts total per window, with bounded exponential backoff for transient failures and the provider's retry delay where available. Authentication/configuration errors stop immediately. Malformed/truncated output remains failed/incomplete, with raw responses and error details retained; never substitute an empty extraction. Resume reuses only successful windows under the identical full build identity. Exhausted failures block complete publication. An explicitly empty, validated extraction is a successful window, while uncertain/rejected claims remain recorded for coverage review.

### Fair comparison and evaluation

Pin the exact resolved v2.19 answering settings, source collection, scene index, dataset version, evaluator and ordered item IDs. If the redesigned tool contract requires pipeline changes, register a derived experimental pipeline identity; do not modify the released v2.19 contract in place. Run the retained index through its legacy reader and report any unavoidable tool/view differences. New variants use the identical experimental pipeline, changing only `entity_index`.

Use a shared sample of 24 source windows: 12 targeting mandatory/adversarial cases and 12 held-out windows selected deterministically across books. Expand the sample if 12 targeted windows cannot cover all mandatory cases; retain selection rationale and labels. Freeze the sample before model execution. Review all sample claims and missed supported assertions, not just successful outputs. Record extraction tokens/costs and manual review findings; no separate verifier requests are planned.

Use the complete pinned set3 question list, three answer repetitions per item, identical evaluator settings, and bypassed answer caches. Measure tool/card cold latency in a fresh isolated process and warm latency after one unmeasured load, with 100 timed calls per condition using a frozen request list. For answer latency, use a fresh isolated answer process for each cold repetition and a preloaded artifact process for warm repetitions; record provider/model warm-state observations separately, since external provider caches cannot be assumed cold. Do not flush production caches. Report sample counts alongside p50/p95 and disclose low statistical power.

### Cost limits and acceptance gates

Phase 1 produces a dry-run window/token estimate and a proposed numeric budget sheet for the review checkpoint. Use repository-configured pricing when available; mark unknown prices explicitly rather than guessing rates. Phase 2 requires explicit token/request limits and, where reliable prices exist, a currency cap for each stage. Account for extraction retries and answering/evaluator requests. Reserve the worst-case next request before dispatch so the local budget cannot be exceeded by starting another call. Sequential execution uses one in-flight request and checks resumable time/storage limits between windows. Set full-build limits from sample measurements before full indexing; there is no unlimited default.

Mandatory gates: all source references/offset checks pass for accepted evidence; zero false merges, invented identities, unsupported parents or attribution promotion on mandatory adversarial cases; no incomplete extraction windows in a published artifact; preserved legacy checksums; zero serving-time model calls to construct card views. Assess sample coverage against manual labels. Set broader numeric coverage, answer-quality and latency thresholds from the measured baseline before full builds, record them before evaluating the new full indexes, and report failures rather than selecting a winner automatically. Full runs remain sequential and resumable, with no automatic deployment.

## Phase 2 execution sequence

After Phase 1 prompt/code review and explicit authorization for Phase 2:

1. Verify protected checksums, installed digests and local provider readiness; pin corpus, collection, prompt/schema, source revision, scene snapshot, answering settings, evaluator, dataset version and question IDs. Measure the existing index as baseline without changing it.
2. Build an isolated, identical sample for each model. Include Erika ownership (support in final window member), first-name address, forged sender identity, allegations, conflicting claims, and held-out entities. Review raw extractions, deterministic validation results, extraction-assessed support and merged cards against the redesigned schema and mandatory cases in `../plan.md`.
3. Check coverage, JSON/truncation failures, attribution, identity errors, false merges and source links. Define numerical quality/latency gates from the measured baseline. Resolve incomplete windows before marking an artifact complete. Review failures before committing to corpus-wide costs.
4. Build each full entity-card index separately, sequentially. Record window counts, failures/retries, wall time, tokens/cost, cache reuse, storage, model identity, source identity and output checksum. Keep the existing index available throughout.
5. Evaluate one completed artifact at a time using identical pinned questions and pipeline settings, then proceed to the next. Record the artifact checksum for every answer. Measure answer quality, citation/attribution quality, tool/model calls, cold/warm card/tool p50/p95 and end-to-end p50/p95. Define cold/warm conditions consistently; do not flush shared production caches. Repeat counts and timing conditions must be fixed before comparing results.
6. Produce a comparison table including the retained baseline and all four variants, extraction failures/coverage, quality, build cost and serving latency. Report tradeoffs without selecting or promoting a replacement automatically.

For every future one-off app command, use the repository-root container wrapper from AGENTS.md, including the Git executable mount and safe-directory variables:

```bash
docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app <explicit-build-or-evaluate-command>
```

The placeholder deliberately is not runnable. Exact commands depend on the independent selector/provider implementation above; existing `--settings` cannot run this matrix correctly today.

## Readiness

Planning, matrix preparation, and Phase 1 code preparation are complete for review. Phase 2 remains gated on the user's review of the Phase 1 prompt and code changes. Provider smoke checks, sample acceptance, baseline measurements, full builds and evaluations remain unstarted. The current index is retained. No model has been loaded or invoked for this preparation.
