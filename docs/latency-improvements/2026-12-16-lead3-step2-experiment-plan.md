# Lead 3 Step 2 — Reduce retrieval latency with v2.30

Deliver a measured reduction in answer latency while protecting correctness on QA.csv. Each target question gets three independent comparisons against its fresh baseline. Run every baseline, candidate, retry, and combined experiment through the Langfuse dataset runner. Keep a running repository report keyed by Langfuse run and trace IDs.

## 1. Establish the baseline first

1. Once v2.30 is committed, pin that commit. Create a clean baseline worktree there. Use separate branches/worktrees for index bypass, repeated retrieval, and retrievals classified as Not useful. Start each candidate from the same baseline commit. Record branch, commit, worktree, and effective pipeline identity before every run. Keep existing working changes intact.
2. In Langfuse, open QA.csv, pin a dataset snapshot, and resolve the exact item IDs for the questions below. Match the input text and record the IDs in the log. Record the effective answer, transformation and embedding models, correctness evaluator, collection names, artifact versions or checksums, and evaluator settings. Use the same service endpoints and settings throughout. When using a linked worktree, ensure its Git metadata is readable inside the container at the paths its Git pointers reference, and that Compose resolves the same data, corpus, and environment as the main checkout.
3. Run **all of QA.csv on unmodified v2.30** before inspecting individual traces. Save the Langfuse dataset run ID, execution ID, per-item trace IDs, report tables, and local result path from the runner. Confirm every expected item has a score, an uploaded trace and complete index telemetry. Resolve failures before taking measurements from the run. Use this run as the reference for answers, scoring and full dataset comparison.
4. Before judging a one-question candidate, rerun that item on the baseline with the same one-item command. Full dataset items can have a different cache history. For later gates, run the same ordered item set on baseline and candidate with comparable process and backend cache conditions. Use a fresh one-off container for each run. Record cache outcomes and compare cold loads and warm accesses separately. If a result is near the threshold or affected by startup/backend noise, alternate baseline and candidate for two additional pairs, retain all results, and use median latency for the decision.

### Completed v2.30 QA.csv baseline

- Langfuse dataset run [af24b78f9a89c758](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/af24b78f9a89c758) and execution `e07587ae-0b36-45eb-8e80-d80705188cb5`.
- Variant `lead3-step2-baseline-full-01`, commit `b12cd1db7d813be55689fe266afd3700f0dde78d`, pipeline identity `pipeline-v2.30-d36309ce`, evaluator `answer_correctness_v2`, cache mode `bypass`.
- Dataset snapshot `2026-12-09T20:35:17.048000+00:00`. All 36 questions scored, with zero evaluation or telemetry failures. The runner verified trace upload and index observations for each item.
- Mean answer latency **16.41 s**, median **15.89 s**, range **3.04–38.07 s**. Mean correctness **0.9662**.
- Results and index tables are in `data/millennium/executions/e07587ae-0b36-45eb-8e80-d80705188cb5/results.json`. Effective configuration, source identity, and artifacts are in `data/millennium/executions/e07587ae-0b36-45eb-8e80-d80705188cb5/manifest.json`. These Git-ignored files are in the primary checkout at `/home/ubuntu/dev/millenium`. From a linked worktree, read them there or use the primary checkout’s mounted data directory. For a handoff to a different host, transfer the execution directory or regenerate the baseline using the pinned command below.

| Sample | Answer latency | Correctness | Langfuse trace ID |
| --- | ---: | ---: | --- |
| Q01 | 24.60 s | 1.000 | [9b155f1635a92bf309489ea823f44d93](http://127.0.0.1:28420/project/millenium/traces/9b155f1635a92bf309489ea823f44d93) |
| Q02 | 22.10 s | 0.925 | [1d9fa915c261e5b00d302c30065d7722](http://127.0.0.1:28420/project/millenium/traces/1d9fa915c261e5b00d302c30065d7722) |
| Q03 | 26.71 s | 1.000 | [6280a150018cfb4e7e87cd2377fd364d](http://127.0.0.1:28420/project/millenium/traces/6280a150018cfb4e7e87cd2377fd364d) |
| Q04 | 21.95 s | 0.967 | [37fecbdccb3bead96012b3da6e0421ac](http://127.0.0.1:28420/project/millenium/traces/37fecbdccb3bead96012b3da6e0421ac) |
| Q05 | 9.54 s | 1.000 | [2299a44506b41f4883c1a0b0c3f9ea35](http://127.0.0.1:28420/project/millenium/traces/2299a44506b41f4883c1a0b0c3f9ea35) |
| Q09 | 30.48 s | 1.000 | [9ee80fa2419582e1002d80dc59dadee7](http://127.0.0.1:28420/project/millenium/traces/9ee80fa2419582e1002d80dc59dadee7) |

Use this dataset run for the full QA.csv comparison. Run matched one-item baselines for the initial candidate gates and separate v2.30 baselines for samples from the other datasets. The implementation agent can run additional baselines as needed for new questions, changed sample sets, or comparable cache conditions. Use the pinned v2.30 configuration and record the reason, settings, and Langfuse run and trace IDs in the experiment log.

### Command template

Run at the root of the selected checkout, with its Compose environment ready. Fill in the pinned snapshot and, for a candidate, the registered draft pipeline ID if it differs from v2.30. Pin the same correctness evaluator for every run. The runner's default comes from `app/evaluation/specs.py`; use its resolved CLI name explicitly.

```bash
set -euo pipefail

dataset_version='2026-12-09T20:35:17.048000+00:00'
pipeline='v2.30'
evaluator='answer_correctness_v2'
variant='lead3-step2-baseline-full-01'
item_flags=()
# For a one-question run:
# item_flags=(--item-id 'RESOLVED_ITEM_ID')
# For three or five, repeat --item-id in this array for each selected item.
# Leave the array empty for full QA.csv.

docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app python -m app.experiments \
    --dataset 'QA.csv' \
    --dataset-version "$dataset_version" \
    --pipeline "$pipeline" \
    --variant "$variant" \
    --correctness-evaluator "$evaluator" \
    --cache-mode bypass \
    "${item_flags[@]}"
```

Use a unique variant such as `lead3-step2-q01-repeat-r01` for each attempt. If settings overrides are needed, put the JSON in the mounted checkout and pass `--settings /workspace/<relative-path>`. Share the same settings across arms except for the candidate's specific change. Confirm the returned dataset run exists in Langfuse and open the individual traces. A local result alone does not complete the run.

## 2. Work through these QA.csv questions in order

| Order | Question | Why it is in the plan |
| --- | --- | --- |
| Q01 | How does Lisbeth Salander acquire her massive personal fortune? | Parent plan smoke case. Compare repeated searches and reads for the source of the fortune with retrieval about its later management. |
| Q02 | what happened to martin vanger? who killed him? | Multiple answer parts and a candidate for repeated name/statistics work. Check that the outcome and cause both remain supported. |
| Q03 | Does Mikael have savior complex? | Interpretive question. Check whether later searches support substantive claims beyond the initial characterization. |
| Q04 | What does Salander ultimately demand from Bjurman? | Grounded factual control. Check that reducing retrieval preserves the complete demand and its citations. |
| Q05 | when was she wearing the armageddon shirt? | Context and timeline control. Check that a reduction leaves enough evidence to distinguish similar scenes. |

These are investigation hypotheses. Use the new v2.30 traces to confirm what each case exercises. If a question lacks the targeted pattern, record that result for the corresponding arm. For a one-item gate with no testable opportunity on Q01, move to the first listed question that shows the pattern. If none do, nominate a QA.csv replacement from the fresh baseline and log its ID, trace, and selection reason before changing code.

### Historical timings and additional slow cases

These measurements are answer wall time from the saved Langfuse experiment results. The fresh v2.30 baseline in Section 1 remains the comparison for QA.csv. The five original questions were most recently measured in the v2.29 OpenAI Luna QA.csv run.

| ID | Dataset | Question | Answer latency | Item ID | Langfuse run |
| --- | --- | --- | ---: | --- | --- |
| Q01 | QA.csv | How does Lisbeth Salander acquire her massive personal fortune? | 10.09 s | `2b47ac9a-3e55-56e4-b0d2-58dbd9bbf6ee` | [ad2991816084a2d3](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/ad2991816084a2d3) |
| Q02 | QA.csv | what happened to martin vanger? who killed him? | 14.86 s | `2e5eecdb-66bc-5c47-b700-f3f46a6f169d` | [ad2991816084a2d3](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/ad2991816084a2d3) |
| Q03 | QA.csv | Does Mikael have savior complex? | 3.89 s | `5491526c-fa73-57bc-98c7-9bfc36fbf9a7` | [ad2991816084a2d3](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/ad2991816084a2d3) |
| Q04 | QA.csv | What does Salander ultimately demand from Bjurman? | 6.60 s | `72d2d675-3064-51e5-afb2-47bb226b49f2` | [ad2991816084a2d3](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/ad2991816084a2d3) |
| Q05 | QA.csv | when was she wearing the armageddon shirt? | 3.74 s | `9cec0dd1-4ede-5f14-8162-8de3c76938a8` | [ad2991816084a2d3](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/ad2991816084a2d3) |

The extra cases use the latest complete comparable four-dataset series (v2.29 OpenAI Luna). Choose the slowest eligible question from each dataset, then the next slowest remaining question across the four. Existing samples are excluded from this selection.

| ID | Dataset | Question | Answer latency | Item ID | Langfuse run |
| --- | --- | --- | ---: | --- | --- |
| Q06 | right-set-3 | what is the summary of the story? | 17.62 s | `8db24d50-f1d6-55b9-bee7-a3c7f99aa3a0` | [df2742793cf66e32](http://127.0.0.1:28420/project/millenium/datasets/cmvcgsorw0005mj7tu0turtdo/runs/df2742793cf66e32) |
| Q07 | right-set-3 | What happened to the cat in Hedeby cabin? | 13.62 s | `e66c3106-c81b-56b2-8732-7c2a52ce2843` | [df2742793cf66e32](http://127.0.0.1:28420/project/millenium/datasets/cmvcgsorw0005mj7tu0turtdo/runs/df2742793cf66e32) |
| Q08 | Additional Questions | How did Mikael found who was in the photo that Harriet was afraid of? | 12.40 s | `8acd68c6-d285-42c3-b33b-ac2fb9833565` | [44b000fa815decb9](http://127.0.0.1:28420/project/millenium/datasets/cmv892lbn0005mj7u0q074bua/runs/44b000fa815decb9) |
| Q09 | QA.csv | What is the importance of the ciggarrete case? | 12.06 s | `09543843-b857-5bcd-ac6c-428ac4eb6501` | [ad2991816084a2d3](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/ad2991816084a2d3) |
| Q10 | set3 | Who helped  Mikael solved the phone numbers mystery in Harriet's diary? | 10.71 s | `7e3cbf3d-3e08-52f2-a0c9-7ad276b0d9ae` | [e7e33ca46b282a54](http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/e7e33ca46b282a54) |

Use Q06–Q10 as additional diagnostic cases. Before testing a change on any of them, run that item's fresh v2.30 baseline with its own dataset and pinned snapshot using the command template. Substitute the dataset for QA.csv and use the corresponding item ID after confirming it in Langfuse. Keep the original QA.csv gates and full dataset decision as written.

## 3. Audit one question, then compare three versions

For each question, open its baseline trace in Langfuse and walk the observations in order. Record answer wall time, model generations and turn count, model processing and generation time when available, tool durations, and synthesis. Use the Step 1 report views for per-index contribution and latency, logical operations by method, physical Qdrant requests, and per-question totals. Record when the first finally cited evidence arrived and when the decisive text actually reached the model. Index latency can include nested work. Use wall time for the speed decision.

For each suspected access, record stage, model turn, tool ordinal, query and filters, artifact, returned ranks and IDs, actual payload shown, and what the next model turn did. Follow the source text through the indexed representation to the payload and answer when evidence or context is missing. Use Langfuse tool observations to inspect the payload rather than inferring it from the index IDs. Distinguish a lookup internal to a tool or precheck from a model-requested repeat.

| Arm | What to change | What to verify on the same question |
| --- | --- | --- |
| A — Index bypass | Test bypassing the entity-card, entity fact-source, and passage name/statistics paths when the baseline shows a candidate. Start with the most promising lookup, then isolate other bypasses as needed to attribute effects. Keep passage and scene retrieval available. Use reversible bypasses and preserve working fallbacks. Check `app/retrieval/search.py`, `app/retrieval/entities.py`, `app/agent/prechecks.py`, and entity, coverage, scene and account tools for indirect dependencies. | Confirm the targeted accesses disappear. Compare name handling, evidence routing, answer quality, Qdrant traffic and latency. Missing citation overlap alone cannot establish that a lookup is unnecessary. |
| B — Repeated retrieval | Start again from v2.30 with all baseline indexes enabled. Identify why the same effective search or read occurs. Reuse identical results within the question or prevent a redundant tool cycle where the model already saw the required text. Preserve reads that expand a snippet, change the window or filters, or supply missing context. | Show which repeated requests or turns disappeared and whether decisive evidence still reached the model. Compare actual text and windows, including repeats across different tools. |
| C — Not useful retrieval | Start again from v2.30 with all baseline indexes enabled and the B change absent. Prioritize an expensive access or model turn with no final-citation overlap on a correct answer. Inspect why it happened, such as an overly broad query, irrelevant ranking, or continued searching after sufficient evidence. Use a generalizable change targeted to the observed cause. | Confirm fewer accesses or turns from the targeted pattern and check for missing facts or grounding. Report Step 1's Not useful count separately from the diagnosed pattern. Correctness at or below 0.5 makes all accesses Not useful under the reporting rule, so a count change alone can mislead. |

For each applicable arm, compare the candidate against that question's matched baseline. Keep a row for each arm even if the disposition is no opportunity or failed. Keep prompts corpus agnostic. Derive changes from evidence delivery or retrieval behavior that can generalize to other questions.

## 4. Expand only after a gate passes

1. Start with the first eligible question. Audit, change one mechanism, run, and compare before investigating the next question. Freeze the candidate commit that passes the one-item gate.
2. Expand that same commit to three questions, including the original case, then five, then full QA.csv. Use the listed order for adding cases. Inspect and report each added question separately. If a candidate needs edits, record a new revision and restart its gates. Stop expanding a failed revision.
3. At each gate, require no individual correctness drop greater than **0.10**. At the three-item, five-item and full gates also require no mean correctness drop greater than **0.05**. Inspect grounding and answer completeness, especially when scores are close or citations change materially. Require an end-to-end latency gain for the gate with the expected reduction visible in the traces. Treat a timing gain within normal run variation as inconclusive.
4. Record substantial, repeatable speed gains even if correctness fails. Include seconds and percent saved, the correctness regression and affected questions, the commit, and trace evidence. Keep these candidates available for later review.
5. Once independent changes pass, test the combined candidate through the same gates against v2.30. Report the full QA.csv deltas for each passing arm and the combination. Attribute gains from the measured runs because overlapping changes may save the same turn.

## 5. Maintain the experiment report as you go

Create `docs/latency-improvements/lead3-step2-experiment-log.md` when execution begins. Put the current question, branch, commit, active arm and next gate at the top. Update the log after every run, including failures and reruns.

| Question and item ID | Gate and arm | Branch and commit | Baseline / candidate Langfuse run and trace links | Wall time and delta | Correctness and delta | Model turns, tool calls, logical accesses, physical requests | Finding and next decision |
| --- | --- | --- | --- | --- | --- | --- | --- |

Under each question, link the four index tables and capture what prompted the access, what changed in payload or timing, what was tried, and whether it should advance. Record the exact command, dataset version, evaluator, artifact identity and effective cache conditions with each run or reference the manifest. Close with the recommended candidate commit, measured speed and correctness on QA.csv, and the list of fast candidates that missed the correctness gate.
