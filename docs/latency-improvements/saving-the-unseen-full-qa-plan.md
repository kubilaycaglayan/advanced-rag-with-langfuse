# saving-the-unseen: full QA.csv combined run

Prepared 2026-12-15. Not started; neither models nor pipeline warmed during preparation.

## Scope

One full execution of all 36 QA.csv questions, pinned version `2026-12-09T20:35:17.048000+00:00`, pipeline v2.27, with exactly `preserve_synthesis_draft=true` and `concise_synthesis=true`. Other experimental options remain off, including first-pass citations and prefilled-abstention skipping. Use the existing isolated checkout `/tmp/millenium-saving-the-unseen-b1ujmo28` and its restored source; do not apply the experimental patch to the main workspace.

Historical full-set reference: run `950344a03eab176d`, execution `2843bf60-1b22-4f7c-8604-b3e996825329`. Its 18.0656s latency is historical, not a fresh warm control. Report this limitation. No additional full control or repeats are scheduled by this plan.

## Warm start

The prepared runner performs two excluded two-question warm-up executions, then the full run in the SAME Python process/container. Warm-ups exercise retrieval, embedding/local initialization, answering, synthesis and actual correctness/citation evaluators. They have separate run labels and never enter full-set statistics. Answer cache mode is refresh throughout; no cached answers are read.

The second warm-up must complete without failures, contain synthesis, record answering-model load times no greater than 1000ms for every call, and have both initial scene probes no greater than 1s. Verify the dataset snapshot and evaluator identity against the five-question study. Immediately before measurement, both `qwen4:35b-a3b` and `qwen3:8b` must be present in their Ollama servers' resident-model lists. Stop before the full run if any gate fails; investigate memory pressure or reloads before retrying, without silently changing model or pipeline settings.

Warm models do not imply identical prompt caches for all 36 questions. Preserve normal prompt processing and generation costs. The answer client does not explicitly set keep_alive; checking actual residency after evaluator activity is essential. Do not unload other models, restart the server, or change global server settings as part of this plan.

At launch, check for competing experiment/model workloads and defer if necessary. During measurement preserve per-call loading telemetry. If reloads recur, retain all raw answers and mark the run cold-affected; do not present its aggregate as a clean warm result or automatically repeat it. No post-hoc deletion of slow questions from a single full-set run.

## Prepared launch (do not execute until instructed)

Run from the repository root. This uses the repository's Git mount and safe-directory requirements and leaves the live app container untouched. PYTHONPATH selects the original isolated source; the runner itself is mounted separately and does not modify that source fingerprint.

```bash
docker compose run --no-deps --rm -T \
  -v /tmp/millenium-saving-the-unseen-b1ujmo28:/workspace \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -v "$PWD/docs/latency-improvements/runners/saving-the-unseen-full-qa.py:/experiment-runner.py:ro" \
  -w /workspace \
  -e PYTHONPATH=/workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app python /experiment-runner.py --start
```

Before launching, verify the isolated source fingerprint still matches `b47bf21fb24bbdc2ab6d41f20737fcf8430baaa704f35fac1c66a5076c285889` from the previous experiment, and inspect active jobs read-only. Check the manifests again when collecting results. Do not infer a warm state from today's inspection: Ollama reported no resident models during preparation.

## Collection and reporting

Require 36 completed answers, zero item/evaluation/telemetry failures, pinned dataset snapshot, unchanged source and evaluator identity. Store warm-up and measured execution/run IDs separately; the runner records IDs before executing, so an interrupted run can be located without starting duplicates. Existing experiment infrastructure persists all outputs and manifests; the additional session ledger goes to `data/millennium/saving-the-unseen-full-qa-SESSION.json`.

Report correctness, answer latency and automatic citation support; compare per-question correctness with the fixed full-set baseline, retain the 0.1 individual limit, review grounding failures directly, and preserve the existing 0.05 mean regression limit as a conservative aggregate check. Explain judge errors without replacing recorded scores. Include latency median/tail, calls, synthesis counts, prompt/generation/load time and unsupported claims in the artifact. Do not adopt or deploy automatically from this run.

Preparation validation: runner parses successfully and its no-argument path is inert. No Docker experiment, warm-up request or model load was performed.
