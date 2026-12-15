# Lead 2 Experiment Log

Status: three pre-change controls, three candidate smoke runs, and 12 expansion item-runs are complete. The smoke gate failed; expansion was run at the user's direction to measure neutral or mixed effects on the remaining questions. This completes the candidate experiment cycle, but not the broader ten-question baseline trace audit; five planned traces remain unaudited as noted in `2026-12-15-lead2-baseline-trace-audit.md`.

## Protocol

- Dataset: `QA.csv`, pinned version `2026-12-09T20:35:17.048000+00:00`; control pipeline `v2.27`; model `qwen4:35b-a3b`; cache mode `refresh`; no settings overrides.
- The three control executions completed before editing `app/agent/prompts.py`.
- Intervention tested as non-default pipeline `v2.29`: remove the arbitrary “Prefer four to eight calls” target and replace it with an evidence-sufficiency stopping instruction. Other prompts and settings were unchanged.
- Exact replacement: “You have a limited number of tool calls (about 16), but there is no target number of calls. Do not repeat a search that returned the same passages unless the new query addresses a specific unresolved part of the question. Search or read only to resolve a missing answer part, material ambiguity, or citation-support gap. When retrieved passages directly support every part of the question and no material ambiguity remains, call submit_answer instead of searching for additional context.”
- The temporary v2.29 manifest and prompt edit were removed after the experiment because the candidate was not adopted. The shipped default remains v2.28; the wording above is retained as the historical experiment record.
- Per-run outputs, scores, tool traces and model-call telemetry are retained locally in the ignored `data/millennium/lead2-experiments/controls/` and `data/millennium/lead2-experiments/candidate-smoke/` directories; the committed log contains the summarized results.
- The four-question expansion used the same candidate pipeline, pinned dataset version, refresh-cache mode, model, and settings. Raw outputs are retained locally in the ignored `data/millennium/lead2-experiments/expansion/` directory.

## Control executions

| Replicate | Execution ID | Items | Status |
| --- | --- | ---: | --- |
| r1 | `cbe6bf9d-2f41-4324-9606-75a700075323` | 5 | completed |
| r2 | `8f9d82c0-3dfd-426a-a00e-12e55214e19c` | 5 | completed |
| r3 | `8ea2f984-ab3f-457f-8d2c-f0fa38fddd2d` | 5 | completed |

## Per-question control metrics

Latency, prompt-processing time, generation time and token counts are `median [min–max]` across three runs. Call/tool/score triples are in replicate order.

| Question | Latency s | Model calls (loop/synthesis) | Tool calls; searches; reads | Prompt eval s | Generation s | Prompt/completion tokens | Correctness r1/r2/r3 | Citation support r1/r2/r3 |
| --- | ---: | --- | --- | ---: | ---: | --- | --- | --- |
| Does Mikael have savior complex? | 30.43 [26.01–45.67] | 5/0, 5/0, 5/0 | 8; 7; 3 | 9.73 [6.72–11.23] | 15.56 [14.19–18.88] | 32038/703 | 1.0/1.0/1.0 | 1.0/0.5/1.0 |
| According to Cecilia, what event changed Harriet greatly? | 24.84 [23.17–36.62] | 5/0, 5/1, 5/0 | 7; 4; 2 | 11.02 [9.93–15.72] | 11.63 [11.20–17.73] | 34042/537 | 0.0/1.0/0.5 | 1.0/0.0/1.0 |
| Who tried to shoot Mikael? | 34.22 [29.30–36.20] | 5/0, 5/0, 5/0 | 9; 4; 5 | 13.52 [10.82–14.45] | 17.76 [16.60–20.40] | 42357/855 | 0.75/1.0/1.0 | 1.0/1.0/1.0 |
| For what crime is Blomkvist tried and convicted? | 23.12 [20.03–24.16] | 5/0, 5/0, 5/0 | 8; 8; 0 | 6.75 [6.64–9.18] | 12.63 [10.86–14.00] | 30068/564 | 0.95/0.95/1.0 | 1.0/0.5/1.0 |
| How does Lisbeth Salander acquire her massive personal fortune? | 29.62 [27.62–35.23] | 5/0, 5/0, 5/0 | 9; 5; 4 | 13.08 [12.48–13.10] | 13.98 [12.71–19.13] | 39444/638 | 1.0/0.975/0.975 | 0.5/0.5/0.5 |

## Smoke candidate: conviction question

Candidate prompt fingerprint: `64b883b366750789c2f18a031eb624c0d4e4622531e47c0a6e4e709147c1e5ee`; candidate pipeline `v2.29`, copied from v2.27 settings and kept non-default.
An initial attempt using v2.27 was rejected before answering because released pipeline fingerprints are immutable (`3a59ba14-c49f-48da-be54-10f87b242035`). The valid candidate runs used v2.29.

| Replicate | Execution ID | Latency | Model calls | Tool calls (search/read) | Prompt eval / generation s | Prompt/completion tokens | Correctness | Citation support |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| r1 | `7c850b62-5604-4441-99a6-d1500cac04f7` | 23.53s | 5 | 8 (8/0) | 6.80 / 11.46 | 30109 / 525 | 1.0 | 0.0 |
| r2 | `d7c7facb-ec70-40b0-bdba-afac2fdcd568` | 23.78s | 5 | 8 (8/0) | 6.61 / 12.18 | 30068 / 548 | 1.0 | 0.0 |
| r3 | `245f21b8-3afb-4ef4-ab5f-38dba3debb25` | 24.26s | 5 | 8 (8/0) | 6.61 / 12.10 | 30091 / 563 | 1.0 | 1.0 |

### Tool-cycle contribution review

- All three candidate runs made five model calls and eight search requests, arranged as four two-search tool batches followed by an answer. There were no passage reads.
- T1 returns `74d7d001`, which directly states that Blomkvist was convicted of libel. T2 searches Harriet/murder verdicts and adds no direct support for that conviction. T3 explores six-murder/Martin queries and again does not establish the charge. T4 returns `1446c5a0`, the explicit aggravated-libel judgment, and a keyword hit repeating the libel statement.
- Thus the prompt change did not reduce search batches or model calls. It changed query wording in later turns, but the model still used all five loop calls despite direct evidence being in context after T1.
- Correctness was 1.0 in all candidate runs. Citation support was 0.0 in r1 and r2, and 1.0 in r3. Evaluator comments cite unsupported extra context in r1 and incompletely supported distinctions in r2; the r3 answer was fully supported.

### Gate result

Control median latency: **23.12s** (20.03–24.16); calls **5**; tool calls **8**; median correctness **0.95**; median citation support **1.0**. Candidate median latency: **23.78s** (23.53–24.26); calls **5**; tool calls **8**; median correctness **1.0**; median citation support **0.0**. Candidate latency was 0.66s slower at the median, calls did not fall, and citation support regressed in two of three runs. **Smoke gate failed.** The user requested expansion despite the failed smoke gate to measure potentially neutral effects.

## Expansion candidate: four remaining questions

The same four items were run once in each of three sequential executions. All 12 item-runs completed with no failed items. Execution IDs: r1 `dd413ea8-023e-4a66-9f18-8e6bbdc9c061`, r2 `7beb310d-c38f-4c8b-b59b-7584c858f94d`, r3 `5fde50ce-6145-4000-98a8-a9742e4f34cd`.

Latency is median [min–max] in seconds. Model and tool calls are shown as r1/r2/r3 triples. Search count is the median across runs. Scores are per-run triples. Each control is compared with the candidate on that same question.

| Question | Control → candidate latency median | Model calls, control → candidate | Tool calls, control → candidate | Searches, control → candidate | Prompt tokens, control → candidate median | Correctness control → candidate | Citation support control → candidate |
| --- | ---: | --- | --- | --- | ---: | --- | --- |
| Does Mikael have savior complex? | 30.43 [26.01–45.67] → 39.94 [31.59–45.04] (+9.51s) | 5/5/5 → 5/5/5 | 8/8/10 → 10/8/9 | 7 → 7 | 32038 → 36670 | 1/1/1 → 1/1/1 | 1/.5/1 → 1/.5/.5 |
| According to Cecilia, what event changed Harriet greatly? | 24.84 [23.17–36.62] → 28.54 [28.36–30.42] (+3.70s) | 5/6/5 → 5/5/5 | 7/8/6 → 8/9/8 | 4 → 5 | 34042 → 40261 | 0/1/.5 → 1/1/1 | 1/0/1 → 1/1/0 |
| Who tried to shoot Mikael? | 34.22 [29.30–36.20] → 30.97 [21.67–32.14] (−3.25s) | 5/5/5 → 4/5/5 | 10/9/7 → 6/8/8 | 4 → 3 | 42357 → 37813 | .75/1/1 → .5/1/.75 | 1/1/1 → .5/1/1 |
| How does Lisbeth Salander acquire her massive personal fortune? | 29.62 [27.62–35.23] → 30.11 [28.31–31.95] (+0.49s) | 5/5/5 → 5/5/5 | 10/9/9 → 9/9/9 | 5 → 5 | 39444 → 39490 | .975/.975/1 → 1/.975/1 | .5/.5/.5 → .5/.5/1 |

Median prompt-evaluation / generation time in seconds (control → candidate): savior 9.73/15.56 → 11.29/18.94; Harriet 11.02/11.63 → 12.96/13.24; shooter 13.52/17.76 → 11.22/17.29; fortune 13.08/13.98 → 13.25/14.32.

Arithmetic means across the same three runs (control → candidate):

| Question | Latency s | Model calls | Tool calls | Searches / reads | Prompt tokens | Prompt eval / generation s | Correctness | Citation support |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Does Mikael have savior complex? | 34.04 → 38.86 | 5.00 → 5.00 | 8.67 → 9.00 | 6.33/2.33 → 6.67/2.33 | 33200 → 37411 | 9.23/16.21 → 11.89/18.24 | 1.00 → 1.00 | .83 → .67 |
| According to Cecilia, what event changed Harriet greatly? | 28.21 → 29.11 | 5.33 → 5.00 | 7.00 → 8.33 | 4.33/2.00 → 5.00/3.00 | 36741 → 39565 | 12.22/13.52 → 12.89/13.81 | .50 → 1.00 | .67 → .67 |
| Who tried to shoot Mikael? | 33.24 → 28.26 | 5.00 → 4.67 | 8.67 → 7.33 | 3.67/4.67 → 3.00/4.00 | 40952 → 35881 | 12.93/18.25 → 10.49/15.90 | .92 → .75 | 1.00 → .83 |
| How does Lisbeth Salander acquire her massive personal fortune? | 30.82 → 30.12 | 5.00 → 5.00 | 9.33 → 9.00 | 4.67/4.33 → 5.33/3.67 | 39234 → 39699 | 12.89/15.27 → 13.51/13.90 | .98 → .99 | .50 → .67 |

### Expansion interpretation

- The intervention did not consistently reduce calls. Candidate model-call counts stayed at five for three questions; the shooter question used four calls once. Median searches fell by one only for the shooter question; the other questions were flat or higher.
- Latency improved for the shooter question, was effectively flat for the fortune question, and increased for the savior-complex and Harriet questions. Candidate prompt-token medians also rose for three questions and were essentially flat for the fortune question.
- Correctness remained high for the savior-complex and fortune questions. Harriet correctness was better in the candidate runs (1.0 all three) than the control runs (0/1/.5). Shooter correctness fell in two candidate reps and recovered to .75 in the third. Citation support was mixed: lower for savior-complex, varied for Harriet and shooter, and improved in one fortune-question replicate.
- Across the four expanded questions, the evidence does not support a general latency or tool-cycle benefit from removing the arbitrary call target alone. One question had a median latency and search reduction; another was near-neutral; two regressed in median latency. The smoke result also showed no search or call reduction.
- Do not promote v2.29 as a general fix. This is a small sample of four question types with three runs each and visible run-to-run quality variance. A follow-up should target a specific avoidable search/read mechanism and be tested against the same per-question metrics.

No candidate is promoted or adopted.
