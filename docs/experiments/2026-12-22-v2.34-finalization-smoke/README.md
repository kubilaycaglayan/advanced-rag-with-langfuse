# v2.34 draft: complete evidence and terminal answers

Date: 2026-12-22. Base: released `v2.33`. The default remains `v2.33`.

## Scope

The draft enables two independently selectable correctness fixes:

- `full_evidence_finalization`: supply complete selected passages to answer synthesis
  and the always-on submission verifier, including the verifier's neighboring passages.
  Preserve row selection, metadata, passage IDs, and citation handling. This removes
  both legacy 900-character slices in `app/agent/submission.py`.
- `tool_free_budget_answer`: omit tool schemas from the terminal `preserve_cache`
  request. Preserve the conversation prefix, appended answer instruction, output
  limit, citation extraction, and empty-answer synthesis fallback. The historical
  mode name remains accepted; exact tool-schema cache reuse is sacrificed when
  this flag is enabled.

Both flags default off for released pipelines and are enabled in the `v2.34`
draft. No released catalog block or release seal is changed. Draft identity is
computed from its current definition and recorded as `pipeline_status: draft`.
The separately configured compact gated verifier is outside this change.

## Validation protocol

`selection.json` pins the first ten data rows of `corpora/millennium/QA.csv`, matched
by exact question text to the Langfuse dataset snapshot. Selection is fixed before
running the candidate. All experiments bypass answer and intermediate caches and
use the existing sequential experiment runner and its managed correctness and
citation evaluators. Each phase starts with an excluded one-question warm-up in
the same process. Models, retrieval settings, and index are inherited from `v2.33`.

The baseline runs before production changes. Regression tests first demonstrate
the bugs, with failing tests committed separately. Focused agent, execution,
settings, and pipeline tests run after implementation. Candidate runs expand from
one to two to five to ten unique selected questions in batches of 1, 1, 3, and 5.
The runner stops on any incomplete execution/evaluation/telemetry or a stage
correctness decline greater than 0.10 against the same baseline items.
Every live run is registered in Langfuse and has a
source manifest and a pinned dataset snapshot under `data/millennium/executions/`.

This is a correctness smoke test, not a release approval or a statistically
controlled performance benchmark. Complete evidence can increase token usage and
context pressure; removing tools may reduce provider cache reuse. The smoke test
may not trigger every repaired branch, so deterministic regressions are required
alongside live answers.

## Test baseline

Before production changes, the existing five-module agent/settings suite ran 116
tests with four pre-existing failures: three settings checks refer to the obsolete
`v2.27` instruction identity and the generated settings reference still describes
`v2.28`. These checks were aligned with the current release while regenerating
the settings reference. All other baseline checks passed. The final eight-module
suite passes all 137 tests, including exact provider payload checks for Ollama,
OpenAI Chat Completions, and OpenAI Responses. Failing regressions were committed
as `26a9003`; the tested fixes and draft are in `d2b0ae4`.

## Smoke results

| Metric | v2.33 baseline | v2.34 draft |
|---|---:|---:|
| Unique questions | 10 | 10 |
| Mean correctness | 0.93000 | 0.91417 |
| Mean citation support | 0.70 | 0.70 |
| Mean answer latency (seconds) | 11.853 | 10.802 |
| Median answer latency (seconds) | 11.965 | 10.400 |
| Agent prompt tokens | 127,149 | 120,879 |
| Agent completion tokens | 3,737 | 3,581 |
| Execution / evaluation / telemetry failures | 0 / 0 / 0 | 0 / 0 / 0 |

All four candidate gates completed. Every selected item appears exactly once across the four measured draft batches. Warm-ups and the separate forced-answer diagnostic are excluded from the table. Latency is the answer runner’s per-item `latency_seconds`, excluding evaluator time. The observed 8.9% lower mean is descriptive: this small, sequential sample does not establish a performance improvement.

| CSV data row | Question | Correctness baseline → draft | Citation baseline → draft | Latency seconds baseline → draft |
|---:|---|---|---|---|
| 1 | Did Salander and Mikael have affair? | 1.0000 → 0.9667 | 1.00 → 1.00 | 16.98 → 17.58 |
| 2 | Who tried to shoot Mikael? | 0.5000 → 0.5000 | 0.50 → 1.00 | 16.38 → 14.47 |
| 3 | What Salander used when she was digging herself up? | 1.0000 → 1.0000 | 1.00 → 0.50 | 5.80 → 5.99 |
| 4 | Who gave the cigarette case to Salander? | 0.9000 → 0.9000 | 1.00 → 0.00 | 5.40 → 5.89 |
| 5 | What is the importance of the ciggarrete case? | 1.0000 → 1.0000 | 0.50 → 1.00 | 21.11 → 18.26 |
| 6 | What is armageddon? | 1.0000 → 0.9500 | 0.50 → 0.50 | 7.55 → 6.33 |
| 7 | when was she wearing the armageddon shirt? | 1.0000 → 1.0000 | 0.50 → 0.50 | 6.71 → 5.13 |
| 8 | what happened to martin vanger? who killed him? | 1.0000 → 0.9250 | 0.50 → 0.50 | 20.74 → 15.21 |
| 9 | Who killed Harriet? | 0.9000 → 0.9000 | 1.00 → 1.00 | 0.65 → 0.65 |
| 10 | Does Mikael have savior complex? | 1.0000 → 1.0000 | 0.50 → 1.00 | 17.21 → 18.51 |

## Answer review and limits

- Raw correctness declined by 0.01583. QA1, QA6, and QA8 received lower scores; the required central answers remained present. QA8 omits the pursuit detail included by the baseline. This is a reason to retain the draft for review, not call the smoke test a quality improvement.
- QA2 remains incomplete in both runs: both identify Miro Nikolich but omit Martin Vanger. Both score 0.50; this is an existing retrieval/answer completeness weakness outside these fixes.
- QA3 and QA4 have unreliable citation-judge explanations. QA3’s supplied evidence explicitly says “She opened it and used it as a scoop.” QA4’s evidence contains the exact quoted sentence naming Miriam Wu. The judge nevertheless claimed those statements were absent and scored them 0.50 and 0.00. `citation-spot-checks.json` preserves the exact supplied evidence, substring checks, and original judge comments. Scores were not overwritten or rescored.
- The natural ten-question sample contains one synthesis call in each run and no budget-forced calls. The synthesis call uses 981 prompt tokens in both runs, so this sample does not demonstrate the long-passage benefit. Deterministic regressions supply evidence over 1,400 characters, with supporting/contradicting facts after character 900, to verify synthesis and all three verifier context passages.
- Always-on verification is covered by deterministic tests; this draft inherits `verification_mode: off` from v2.33. The separate gated verifier’s existing 700-character limit is unchanged.
- Full evidence can still increase context pressure for long passages or many verifier contexts. Omitting tools can reduce prompt-cache reuse. The sample does not quantify either worst-case effect.

## Forced-answer diagnostic

The same QA1 item was run separately with `agent_max_turns: 1` using `forced-probe-settings.json`. It reached `agent_stopped: budget`, made one tool-selection call followed by one forced-answer call, and returned a nonempty answer with valid citations. Correctness was 0.95, citation support 1.00, with no execution, evaluator, or telemetry errors.

The live forced-answer observation records `tool_schema_characters: 0` and purpose `forced answer`; the retained proof is `forced-request-check.json`. This checks the repaired provider request, not merely the instruction to avoid tools. This diagnostic is excluded from the ten-question comparison.

## Registered runs

| Phase | Execution ID | Langfuse run |
|---|---|---|
| baseline-warmup | `368f70d8-af7e-42be-a52d-710f1260e293` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/4c8b5b86e8ee2077) |
| baseline-smoke | `09f9ac96-6110-4dad-ad4a-81651e49e0e9` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/ca898c62c0b71360) |
| draft-warmup | `1710c514-4da5-4ecd-b1fd-46f5f2f70bc6` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/1166650294c64a54) |
| draft-stage1 | `d8d31041-3f31-4d0c-ba63-cf4711831152` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/9a86bb3a9f8cafe5) |
| draft-stage2 | `1591da75-aed7-4ff9-9342-0794a8a784e9` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/e1fba2ede98a040c) |
| draft-stage5 | `d7e99373-8ad2-4260-8c3d-9d9c8e8b48db` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/47878f3bdfd089a6) |
| draft-stage10 | `ac424314-db4f-49e8-9d53-8847246fa026` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/d2b33cc09e193b11) |
| forced-probe | `b951bd11-c1a7-48e2-84ab-1c8f4e6bc6fd` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/d101649654950d91) |

Full results and manifests are under `data/millennium/executions/<execution_id>/`. `comparison.json` retains both answers, unmodified evaluations, per-item latency, and trace IDs for all ten questions. `selection.json` freezes the question selection and dataset timestamp. `tests.log` records the passing focused suite.

- Baseline: Git `7fd3aa692b3556bec374af0e6a591bf6693e0668`, source fingerprint `78717f552863529745d888356a3a1aceca4032809cbf7d22b89753de2670eee7`.
- Draft: Git `d2b0ae4b379b83e2f9c523627479792664519cc2`, source fingerprint `66a3cfef3ba419af2abab4d3400a90348acb35d50182aaf0824b565c9e6e45db`.

## Reproduction

Run from the repository root with the existing app image. This uses an isolated app container and leaves the live app container untouched. The baseline command runs the released behavior; model/judge outputs may vary from the recorded pre-change baseline.

```bash
docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app env PYTHONPATH=/workspace python -u \
  docs/experiments/2026-12-22-v2.34-finalization-smoke/run_smoke.py \
  --pipeline v2.34 --label draft-rerun --staged \
  --reference-results /data/millennium/executions/09f9ac96-6110-4dad-ad4a-81651e49e0e9/results.json
```

For the baseline, replace the final two argument lines with `--pipeline v2.33 --label baseline-rerun` (no `--staged` or `--reference-results`). The same container prefix can run the focused checks:

```text
python -m unittest tests.test_agent_finalization tests.test_pipeline_drafts tests.test_agent tests.test_agent_execution_contract tests.test_latency_optimizations tests.test_pipelines tests.test_settings_definitions tests.test_current_contract -q
```

To repeat the forced probe, use the same container prefix with:

```text
python -m app.experiments --dataset QA.csv --dataset-version 2026-12-09T20:35:17.048000+00:00 --pipeline v2.34 --variant v2.34-forced-probe-rerun --cache-mode bypass --settings docs/experiments/2026-12-22-v2.34-finalization-smoke/forced-probe-settings.json --item-id 785e319a-89a1-5950-96cf-f99a23162a87
```

## Disposition

Both fixes are implemented and regression-tested. The smoke test completed successfully as an execution check, with the small raw correctness decline and evaluator issues above left visible for review. `v2.34` remains a selectable draft; `v2.33` remains the default. No release seal, live service, or deployment was changed.

