# Entity-card extraction model comparison

Use the [entity-card plan](../plan.md) as the scope. The four intended Ollama variants are recorded
in `matrix.json`, together with historical model digests and protected legacy-file checksums.

Build separate entity-only artifacts sequentially with the same reviewed schema, prompt, settings
and implementation: gemma4:26b, qwen3.6:35b, qwen3:8b, qwen4:35b-a3b. Check installed digests before
running; do not treat a retained legacy snapshot as a fresh Gemma extraction. Do not rebuild passages,
scenes or embeddings, change production defaults or replace existing artifacts.

The v2 CLI is described in [the refactor review](../phase-1-review.md). It uses model/digest inputs,
explicit inference confirmation and bounded requests/tokens/time/storage. It does not use per-build
hashed authorization files or a separate evaluation protocol. The matrix is planning/history data,
not runtime configuration or permission to start inference.

After explicit approval, review isolated samples (including omissions and identity joins) against
the baseline before full builds. Later answer evaluations use the repository's existing experiment
CLI with `entity_index` in settings and bypassed caches; keep pipeline, corpus, questions, evaluator
and hardware fixed. Distinguish redesign effects against legacy from model effects among new indexes.
No automatic next-variant execution, winner selection or deployment.
