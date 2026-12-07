# Entity-card refactor review

The [simplified plan](plan.md) is the scope. No new inference or indexing was run for this refactor.
The earlier Gemma smoke failed the v1 reference-ID contract; its raw data remains untouched under
`data/millennium/entity-card-experiments/smoke-tests/`. It is not an accepted index.

## What changed

* v2 model output has only entities and atomic claims, with one local entity-ID space.
* Input uses p1–p6 labels and source text. Models do not repeat source hashes or count offsets.
* Exact quotations are located and checked by code. Names are normal qualified property claims.
* A small optional known-entity list supports cross-window resolution in the same extraction call.
* Code retains qualifications, direct provenance, conservative merging, fixed topics and shared views.
* Removed separate comparison/evaluator request interception, cold-process/benchmark orchestration,
  sample-selection workflows, hashed approval files, generated patch bundles and duplicate schema docs.
  Existing experiment/evaluator behavior is unchanged except selecting an entity artifact read-only.

The [schema notes](schema.md), `app/entity_cards/schema.json`, and
`app/entity_cards/extraction-system.txt` are the contract—not a second larger planning specification.
Versions are entity-claims-v2 / quote-spans-v2 / qualified-exact-v2 / entity-topics-v2.

## Commands (do not start inference without explicit user approval)

Run repository commands from the root; use the one-off container wrapper in AGENTS.md.

```bash
# Safe preparation: no model call.
python -m app.entity_cards contract
python -m app.entity_cards inventory --pipeline v2.19 --output /tmp/entity-sources.json
python -m app.entity_cards prepare --inventory /tmp/entity-sources.json \
  --model MODEL --digest INSTALLED_DIGEST --max-windows 1

# Only after approval: same build path, one-window smoke, explicit limits, separate artifacts.
python -m app.entity_cards build --inventory /tmp/entity-sources.json \
  --model MODEL --digest INSTALLED_DIGEST --max-windows 1 --confirm-inference \
  --max-requests 1 --max-tokens 65536 --max-seconds 900 --max-storage-bytes 67108864
```

Limits are ceilings, not a promise of completion; no automatic next-model run or promotion.
At most three attempts per window, with successful checkpoints reused only under the same identity.
Keep all four extraction models on the same reviewed contract. Use existing experiment commands
for later answering evaluations, not a new evaluator framework. Review samples and set baseline-
dependent quality/latency gates before approving full builds. Context/output capacity and interpretation
quality remain to be tested on the new contract; offline tests are not real model acceptance.

## Offline verification

* 52 focused entity-card tests pass; the full suite has 305 passed and the same six failures
  reproduced on the untouched baseline (169 subtests passed). No new failures in this run.
* Network access was disabled during tests. Extraction and model routes were mocked; no new
  smoke test, corpus indexing or model download was performed.
* The effective prompt is 3,186 UTF-8 bytes, down from 10,313 in v1 (about 69% smaller).
  This is a text-size comparison, not a measured token/latency improvement.
* All eight protected legacy data files and three prompt/catalog reference fingerprints match.
  Python compilation, JavaScript syntax, Compose validation and whitespace checks pass.
* The simplified plan, corpus data, pipeline catalog/defaults and unrelated work are unchanged.

The refactor is for review, not proof of extraction quality. A new explicitly authorized smoke
test and manually reviewed samples are still required before a full build.
