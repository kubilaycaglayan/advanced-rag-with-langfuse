# Entity cards — Phase 1 review checkpoint

**Status: implementation prepared for review, not deployed or corpus-accepted.**
No real extraction/provider readiness calls, sample indexing, baseline evaluations or full
re-indexing were started. Offline synthetic builds/tests and a read-only EPUB size/window
estimate were performed. The live app and visualization containers, `.env`, production
selection, existing extraction cache and retained snapshots were not changed.

Phase 2 still requires the user's explicit approval after reviewing this packet. Completion
of this implementation is not approval to load a model or start a corpus build.

## Review artifacts

* Exact effective Millennium prompt: [`review/effective-prompt.txt`](review/effective-prompt.txt).
  It includes the schema and fixed topic configurations; it is the same prompt for all four models.
* Canonical schema: [`../../app/entity_cards/schema.json`](../../app/entity_cards/schema.json).
  Field types, enums, nulls, identity/merge rules and accepted/rejected semantics: [`schema.md`](schema.md).
* Seven complete synthetic examples: [`review/schema-examples.json`](review/schema-examples.json),
  covering relationships, direct properties, allegations, impersonation, conflicts/times,
  unresolved references and adopted name usage. These are not actual model results.
* Code patch: [`review/implementation.patch`](review/implementation.patch). The worktree itself
  is authoritative; the patch includes newly added implementation/test files, not only tracked diffs.
* Independent model/digest configuration and pending gate: [`model-comparison/matrix.json`](model-comparison/matrix.json).
* Proposed numeric caps: [`review/budget-sheet.json`](review/budget-sheet.json).
* Inference-free corpus estimate: [`review/dry-run-estimate.json`](review/dry-run-estimate.json).
* Offline test report: [`review/test-results.md`](review/test-results.md).

## What changed

The implementation is isolated in `app/entity_cards/`: contract/schema/prompt, deterministic
validation, conservative merging, provider adapter, bounded/resumable build, immutable registry,
shared projections/readers, source/scene pinning, sample selection, cold/warm evaluation and
card-view benchmarking. Existing entity readers, all answering helpers/prechecks, API readiness
checks, experiment execution/metadata/cache identities and visualization use the same selector.
Container files install the source validator and make the shared loader/config available.

Versions: `entity-claims-v1`, `source-integrity-v1`, `qualified-exact-v1`, `entity-topics-v1`;
new derived answering runs advertise `entity-card-view-v1`. Released v2.19/v2.20 catalog blocks,
legacy extraction prompt/hash and scene/passage identities remain unchanged. Legacy snapshots
remain readable; new builds cannot silently use the obsolete extraction contract. Selecting a
missing artifact fails, and evaluating or selecting an artifact cannot invoke the general builder.

### Prompt differences from legacy

The old prompt asked for loosely typed mentions and one free-text fact, with a 1,500-token cap
and no passage IDs or support localization. It encouraged treating other names as entity types.
The new prompt requires atomic structured claims, fixed classes/topics, unresolved references,
qualified name usage, explicit attribution/authorship, exact source spans, support assessments,
complete-output signaling and separate extraction context. It repeats the attribution check
for **every** claim. No independent verifier/adjudicator call was added.

New builds use a mandatory new prompt key (`entity_claims_v1_system` for optional **appended**
corpus guidance), not a fallback to `entity_extraction_system`. Existing Millennium/The Alienist
profiles have no such override. Corpus guidance cannot remove the shared base/schema contract.

## Verification and honest limits

The final test report distinguishes new tests from full-suite failures reproduced on the untouched
HEAD checkout. All tests run with outbound socket connections disabled. Model routes are mocked.
Python test-only packages were installed into a temporary mounted directory, not the live image.
No model downloads occurred.

All eight protected data-file checksums match the planning matrix. The legacy prompt and released
pipeline catalog/fingerprint files also match their original reference checksums. No existing
index/cache file was rewritten. Source collection readiness is **not** established by those file
checksums or by the offline EPUB estimate: Phase 2 must read and pin active Qdrant sources/scenes.

The offline EPUB estimate gives **5,522 passages, 972 windows**, initially 972 extraction requests
per model or a maximum 2,916 attempts. Conservative full-request byte-based token reservations
are not measured tokens: median 36,676, p95 37,661, maximum 38,955 per attempt in this estimate;
worst-case three-attempt total 106,078,842 per model. No window exceeded the provisional shared
65,536 context reservation bound. This is not provider-capability or coverage validation.

The shared 12,288-token output cap provides headroom over the synthetic structured fixture; it is
provisional, not proof of real-window completeness. All four models must pass the same sample
contract. Any prompt/budget/schema change after sampling invalidates comparability and requires
new identities and repeated samples for all models.

### Still awaiting Phase 2 evidence

* A **human-reviewed frozen corpus sample** and baseline tool/API measurements: no human has
  reviewed new real model output, because none exists. Synthetic fixtures do not substitute for it.
* Actual extraction coverage, attribution/identity accuracy, false/missed merges, answer quality,
  build duration/tokens/storage/failure rates and cold/warm serving/answer latency. No speedup claim.
* Across-window identity resolution is deliberately conservative: names alone never merge cards.
  Explicit reviewed source-anchored redirects unify disjoint mentions. Without them, missed
  duplicates are expected; measure and review that limitation rather than hiding or guessing identities.
* The numeric broader quality/latency gates depend on baseline measurements. The mandatory
  adversarial gates are fixed; broader thresholds are not invented in this patch.
* The comparison guard can bound local Ollama evaluators and the configured Luna HTTP answering
  route. **Codex/opencode evaluator executors are rejected** because their present gateways/CLI
  do not expose enforceable output caps. A reviewed bounded evaluator protocol is necessary;
  there is no fallback or silent evaluator substitution. If that executor is required, its gateway
  limit support remains additional work before its evaluation can run.
* The card benchmark measures projection/payload latency, not HTTP network latency or every
  passage-tool dependency. End-to-end cold/warm evaluations separately record answer timings;
  external provider/model cache warmth cannot be assumed cold and must be logged by the operator.
* No real redesigned artifact exists to inspect in a browser. UI checks are offline payload and
  JavaScript checks; actual sample rendering remains a Phase 2 inspection step.

## Proposed commands — review only, do not run inference yet

Run at the repository root. Rebuilding an image does not restart the live service; do not run
`compose up`, change defaults, replace snapshots or use the general `build_index` entry point.
After authorization, build the app image with the new pinned source-validator dependency if needed.

```bash
# Preparation/testing only; not a model call or indexing command.
python -m app.entity_cards contract --output /tmp/entity-card-contract
python -m pytest -q tests/test_entity_cards_v1.py
node --check frontends/index-visualization/static/entity-cards.js

# Required wrapper for later one-off app commands:
app_oneoff() {
  docker compose run --no-deps --rm -T \
    -v "$PWD:/workspace" \
    -v "$(command -v git):/usr/local/bin/git:ro" \
    -w /workspace \
    -e GIT_CONFIG_COUNT=1 \
    -e GIT_CONFIG_KEY_0=safe.directory \
    -e GIT_CONFIG_VALUE_0=/workspace \
    app "$@"
}
```

**Only after explicit Phase 2 approval:**

```bash
# 1. Pin existing sources/scenes read-only. Never infer the answering snapshot from a UI default.
app_oneoff python -m app.entity_cards inventory --pipeline v2.19 \
  --output data/millennium/entity-card-experiments/pinned-sources.json

# 2. Review at least 12 exact targeted windows covering every mandatory case.
# targeted.json is an array of {members:[full IDs in order],cases:[case keys],rationale:"..."}.
# sample adds 12 deterministic held-out windows across books; expand targets for coverage.
app_oneoff python -m app.entity_cards sample \
  --sources data/millennium/entity-card-experiments/pinned-sources.json \
  --targeted /workspace/targeted.json \
  --output data/millennium/entity-card-experiments/pinned-sample.json

# 3. Prepare ONE explicit variant. No provider call, build or queueing occurs here.
app_oneoff python -m app.entity_cards prepare --variant gemma4-26b \
  --sources data/millennium/entity-card-experiments/pinned-sample.json

# 4. After reviewing that identity, write an authorization file with:
# {"phase_2_authorized":true,"build_contract":"<exact prepare hash>"}
# Explicit reviewed identity redirects can be supplied with --resolutions on BOTH prepare/build.
# The following caps are a proposal for exactly 24 windows, not an unlimited default.
app_oneoff python -m app.entity_cards build --variant gemma4-26b \
  --sources data/millennium/entity-card-experiments/pinned-sample.json \
  --authorization /workspace/sample-gemma-authorization.json \
  --max-requests 72 --max-tokens 4718592 --max-seconds 43200 --max-storage-bytes 536870912
```

Review every sample claim **and missed assertion**, including rejected output and invalid citations.
Run the same sample/contract explicitly for `qwen3.6-35b`, `qwen3-8b`, `qwen4-35b-a3b`, in order;
there is no automatic next-variant loop or model fallback. Select suitable reviewed source-anchored
identity decisions and record missed-duplicate effects. Full builds require a separate matching
full-source authorization with `full_build_authorized:true` and `sample_acceptance` containing
`reviewed`, `mandatory_cases_passed`, `coverage_reviewed`, `baseline_dependent_gates`, `review_checksum`.
No full-build caps or approvals are supplied here.

Evaluation protocol files must pin: `dataset_version`, complete ordered `item_ids`,
`dataset_snapshot_sha256`, `evaluators_hash`, `evaluator_id`, `evaluator_models` (the effective local judge names/digests/provider URLs), `pipeline_config_hash`, `agent_settings_hash`,
`source_inventory_hash`, `scene_inventory_hash`, `evaluator_output_cap`, `condition` (`cold` or
`warm`), and any identical answering `settings`/explicit `correctness_evaluator`. Dataset version,
IDs, evaluator hashes, baseline gates and actual artifact IDs remain unknown until authorized
pinning/review; placeholders below are deliberately **not executable approvals**.

```bash
# Freeze/print a legacy evaluation identity without inference or enqueueing.
app_oneoff python -m app.entity_cards prepare-evaluation --legacy \
  --protocol /workspace/frozen-cold-protocol.json

# Evaluation authorization: {"phase_2_authorized":true,"evaluation_contract":"<printed hash>"}.
# One condition and one index at a time; three repetitions, bypassed answer/intermediate caches.
app_oneoff python -m app.entity_cards evaluate --legacy \
  --protocol /workspace/frozen-cold-protocol.json \
  --authorization /workspace/legacy-cold-authorization.json \
  --max-requests 5000 --max-tokens 20000000 --max-usd 10 \
  --max-seconds 43200 --max-storage-bytes 2147483648

# Later use --entity-index ec1_<completed-build-hash> INSTEAD of --legacy.
# Re-prepare/re-authorize each artifact/condition; keep all other frozen protocol fields identical.
```

Cold evaluations use a fresh isolated process per item/repetition. Warm evaluations preload
source/card data once without an unmeasured model call. Evaluations never use the live job queue
or build missing indexes. Completed artifacts and evaluation results are not overwritten.
The separate `benchmark` command requires a frozen request-list file, completed artifact and
matching `benchmark_contract` authorization, and measures 100 cold/100 warm card payload calls.
The visualization can inspect a completed artifact with `--entity-index ec1_<hash>` through the
same loader; no file renaming or production promotion is involved.

## Readiness summary

| Milestone | State |
|---|---|
| Planning / versioned design | Complete for review |
| Phase 1 code, prompt, offline fixtures | Prepared for review; limitations above disclosed |
| User prompt/code review | Pending |
| Phase 2 authorization | Not granted |
| Real provider checks / inference | Not started |
| Corpus baseline / human-reviewed sample acceptance | Not started |
| Full rebuild / automatic promotion | Not started / no automatic promotion |
| Full-index readiness | **Not established** |
