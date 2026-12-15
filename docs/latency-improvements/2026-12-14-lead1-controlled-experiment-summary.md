# Lead 1: controlled experiment cycle and final combination

Date: 2026-12-14

Status: all four full runs complete. Completed full-set results: 4/4 datasets, 90/90 questions.

## Queue outcomes

| Item | One-question stage | Five-question stage | Decision |
| --- | --- | --- | --- |
| Repair selection | Audited all 12 historical synthesis calls | Not applicable | No separate implementation justified; concrete cases assigned to the other items |
| Prefilled abstention skip | Salt 10.17s → 5.83s, correctness/support 1.0 | Mean 14.34s → 14.13s; numerical limits pass, no new material grounding issue found | Adopted; commit `4a1a133` |
| Citation-only repair | 16.79s → 19.93s; repair rejected and synthesis still required | Not run after smoke failure | Not adopted; implementation archived |
| Preserve synthesis draft | Initial test did not synthesize; medical 17.47s → 12.44s but unsupported details remained/expanded | Not run after quality failure | Not adopted; implementation archived |
| Concise synthesis output | Initial test did not synthesize; medical 12.34s → 12.14s, smaller output but inconclusive total benefit and grounding concern | Not run | Not adopted; implementation archived |
| Focus synthesis evidence | Medical 12.37s → 9.39s, correctness/support 1.0 | Mean 15.63s → 18.53s; broader answers had unreflected problems | Not adopted; implementation archived |

The original first-pass citation option was adopted by explicit user decision despite five known full-test correctness regressions; its code, configuration and original results are committed as `cf30d58`. The user explicitly confirmed including it in the final combination. This decision is distinct from passing all experimental gates. Each newly adopted option has its own code-and-documentation commit. Failed attempts, inconclusive smoke runs and archived implementations are retained in `2026-12-14-lead1-controlled-experiment-log.md` and `results/`.

## Final combination and conditions

Configuration: `configs/lead1-final-combined.json` enables only `first_pass_citations=true` and `skip_prefilled_abstention_synthesis=true` on `v2.27`. All rejected source changes were removed before final validation. These experiments did not change the released catalog/default or deploy the live app. An unrelated live-app restart during QA.csv is documented below.

Each candidate was tested independently with other experimental flags off. Actual trace use was checked before expansion; several faster smoke runs were correctly recorded as inconclusive because the option did not run. Every executed five-question comparison and single-question attempt is retained. The final operational smoke compared the accepted citation option alone with the combination on the fortune question: 23.92s → 21.16s, correctness 0.975 and support 0.5 in both. Neither used the new skip, so that smoke does not isolate additional savings.

Full validation runs are sequential, as are questions within each run (`max_concurrency=1`). They pin the same four dataset versions as the original saved `v2.27` baselines, refresh answer caches, and use existing dataset answers and correctness/citation evaluators. The comparison also includes the previously accepted citation-only full runs. Full comparisons use historical runs, not new complete controls; cache state, server variation and changed retrieval paths limit causal interpretation. Do not add synthesis costs to prompt/generation costs: they overlap.

The restored accepted source passed all 52 relevant latency, settings, answer-settings and pipeline checks both before and after the final runs. Earlier rejected-candidate unit checks passed too, but did not override failed experiments.

## Full-dataset results

| Dataset | Questions | Original latency | Citation-only latency | Combined latency | Original correctness | Citation-only correctness | Combined correctness |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Additional Questions | 11 | 26.77s | 26.38s | 24.21s | 0.7879 | 0.9220 | 0.9045 |
| set3 | 15 | 23.71s | 24.82s | 22.16s | 0.9867 | 0.8729 | 0.9243 |
| right-set-3 | 28 | 24.08s | 23.22s | 23.43s | 0.9199 | 0.9692 | 0.9640 |
| QA.csv | 36 | 18.07s | 16.29s | 16.55s | 0.9567 | 0.9194 | 0.9762 |

| Dataset | Original citation support | Citation-only support | Combined support | Synthesis calls, original → citation-only → combined | New skip used |
| --- | ---: | ---: | ---: | ---: | ---: |
| Additional Questions | 0.7727 | 0.8636 | 0.9545 | 1 → 1 → 0 | 0 |
| set3 | 0.6000 | 0.7000 | 0.7000 | 0 → 1 → 1 | 0 |
| right-set-3 | 0.7857 | 0.7857 | 0.8036 | 9 → 4 → 3 | 0 |
| QA.csv | 0.6667 | 0.7500 | 0.7361 | 12 → 5 → 2 | 2 |

Weighted mean answer latency: **21.94s → 20.56s**, 6.3% faster versus the original baseline; citation-only mean is 21.10s. Combined versus citation-only: +2.6% speed change. Weighted correctness: 0.9296 → 0.9550; support: 0.7056 → 0.7778.

For QA.csv only, the remaining gap to the fixed 2.8985s bare-LLM reference is 13.65s; 10.0% of the original gap is removed. This empirical reference is not a promise that retrieved, cited answers can reach bare-model latency.

## Guardrails and provenance

| Dataset | Individual limit vs original | Mean limit vs original | Individual limit vs citation-only | Mean limit vs citation-only |
| --- | --- | --- | --- | --- |
| Additional Questions | PASS | PASS | FAIL | PASS |
| set3 | FAIL | FAIL | FAIL | PASS |
| right-set-3 | FAIL | PASS | FAIL | PASS |
| QA.csv | FAIL | PASS | FAIL | PASS |

### Additional Questions

Pinned version: `2026-11-30T11:07:56.984000+00:00`. Snapshot match: True; evaluator identity match: True. Candidate failures: 0; scoring failures: 0; telemetry failures: 0.

Original run `c07b7be21a9d0bcc`, citation-only run `e53c88d01a14514e`, combined run `5115ea549b7afda6`; combined execution `2e24463b-efc8-427f-8ff6-a338c4c22337`.

Median latency 24.55s → 23.97s; p95 (nearest rank) 59.16s → 45.28s. Calls/question 4.09 → 4.00. Prompt processing/question 8.35s → 8.28s; generation 14.99s → 12.68s.

Questions exceeding an individual correctness-drop limit:

| Question | Original | Citation-only | Combined |
| --- | ---: | ---: | ---: |
| How did Mikael found who was in the photo that Harriet was afraid of? Who helped him, and how did he trace? Do not answer with only 1 specific detail, sum up the plot of this specific event | 0.5000 | 0.9750 | 0.4500 |


### set3

Pinned version: `2026-11-30T14:14:59.843000+00:00`. Snapshot match: True; evaluator identity match: True. Candidate failures: 0; scoring failures: 0; telemetry failures: 0.

Original run `f9f826532bf97e8c`, citation-only run `35ae8d1a9417d073`, combined run `f8568d42613fedde`; combined execution `03f99cf0-307d-44d8-ad30-247df3668573`.

Median latency 22.05s → 23.10s; p95 (nearest rank) 35.06s → 35.90s. Calls/question 3.93 → 3.87. Prompt processing/question 8.35s → 7.37s; generation 13.65s → 12.87s.

Questions exceeding an individual correctness-drop limit:

| Question | Original | Citation-only | Combined |
| --- | ---: | ---: | ---: |
| Who is Lisbeth Salander? | 1.0000 | 0.9600 | 0.5400 |
| What are  the nicknames used in the book? | 1.0000 | 1.0000 | 0.5000 |


### right-set-3

Pinned version: `2026-11-30T14:23:35.216000+00:00`. Snapshot match: True; evaluator identity match: True. Candidate failures: 0; scoring failures: 0; telemetry failures: 0.

Original run `2b81b56d14915ba7`, citation-only run `66bd36f22515765a`, combined run `9cc456c7a664e5d0`; combined execution `4700d34f-2e58-4f37-997c-275e94f18792`.

Median latency 22.76s → 18.68s; p95 (nearest rank) 50.04s → 47.21s. Calls/question 3.82 → 3.50. Prompt processing/question 8.47s → 8.18s; generation 13.79s → 13.18s.

Questions exceeding an individual correctness-drop limit:

| Question | Original | Citation-only | Combined |
| --- | ---: | ---: | ---: |
| what is the summary of the story? | 1.0000 | 1.0000 | 0.7667 |
| What is the relationship between Berger and Mikael? | 0.4833 | 1.0000 | 0.4667 |


### QA.csv

Pinned version: `2026-12-09T20:35:17.048000+00:00`. Snapshot match: True; evaluator identity match: True. Candidate failures: 0; scoring failures: 0; telemetry failures: 0.

Original run `950344a03eab176d`, citation-only run `4c2b76c2e2e0e5de`, combined run `2a57c8c1ee1ba1a5`; combined execution `b04eff6d-cc71-4600-8c50-6096c0b656b6`.

Median latency 16.49s → 14.25s; p95 (nearest rank) 34.14s → 37.04s. Calls/question 3.50 → 3.19. Prompt processing/question 6.65s → 5.82s; generation 9.92s → 9.08s.

Questions exceeding an individual correctness-drop limit:

| Question | Original | Citation-only | Combined |
| --- | ---: | ---: | ---: |
| For what crime is Blomkvist tried and convicted? | 1.0000 | 0.9500 | 0.7750 |

## Final decision

The combination fails one or more correctness guardrails. Keep the adopted options available with their recorded decisions, but do not silently release this combined configuration as the default. The final run is evidence about the accepted combination, not a reversal of the user’s explicit citation-option adoption.

Full item-level answers, scores, evaluator explanations, traces, trace IDs and before/after measurements: `results/2026-12-14-lead1-final-combined.json`. Manual review and the status of the five previously accepted regressions are recorded below.


## Five previously accepted regressions

All five prior citation-only regressions return within the 0.1 original-baseline numerical limit in this combined run. This is an observed score recovery, not proof of a causal fix: the new abstention skip is not used on any of these five questions, and other model/retrieval paths changed.

| Dataset | Question | Original | Citation-only | Combined | Outcome in this run |
| --- | --- | ---: | ---: | ---: | --- |
| set3 | Who are the top 10 most important characters? | 1.0000 | 0.5000 | 1.0000 | Within numerical limit |
| set3 | Why Mikael agreed to work for Henrik? | 1.0000 | 0.0500 | 0.9500 | Within numerical limit |
| set3 | How Salander survived with a bullet in the head? | 0.9750 | 0.7250 | 1.0000 | Within numerical limit |
| QA.csv | Who tried to shoot Mikael? | 1.0000 | 0.7500 | 1.0000 | Within numerical limit |
| QA.csv | Who shoots and kills Alexander Zalachenko in Sahlgrenska Hospital? | 0.9667 | 0.0000 | 0.9333 | Within numerical limit |

## Manual review and interpretation

The combined run has **four** individual correctness-limit failures against the original baseline and **six** against the previously accepted citation-only run. The union contains six questions. set3 also exceeds the allowed 0.05 dataset-mean decrease against the original baseline. Better weighted averages do not override these failures.

- The Additional Questions photo-investigation answer follows the wrong photograph/event, omits the relevant helper/tracing clues and incorrectly asserts that nobody helped. It drops 0.975 → 0.45 relative to the accepted run, despite its smaller decline from the weaker original 0.5 score.
- The set3 character-profile answer misses the Milton Security role and substitutes a narrower newspaper-research role. The nickname list omits important examples from its qrels, including Wasp, Mimmi and Plague, while listing peripheral aliases. Both exceed the individual correctness limit.
- The right-set-3 story summary invents identities and events, including a murdered “Cecilia Steiner” and “Dag Vanger (Henrik's son).” Its judge explanation incorrectly says some explicitly mentioned facts are absent, but independently visible factual errors still justify treating the answer as a failure. The Berger/Mikael answer covers the affair but omits the professional relationship and other requested reference facts.
- The QA.csv conviction answer names the correct offence, libel/defamation, but invents the financier's name as “Jaan Willem Wennerström” rather than Hans-Erik Wennerström. Correctness falls 1.0 → 0.775 from the original and 0.95 → 0.775 from the accepted citation-only run.

The new skip runs only on the total-solar-eclipse and table-salt questions, both with correctness 1.0 and the expected no-source-answer response. Their final latencies are 4.53s and 2.40s. It does not run on any of the six failed questions. Therefore neither the broader score recoveries nor failures can be causally isolated to that option by comparing these historical full runs. The targeted smoke/five-question work remains the direct evidence for its intended mechanism; the overall full-run differences include model/retrieval/cache variation.

Synthesis calls across all 90 questions fall **22 → 11 → 6** (original → citation-only → combined), but the new skip directly explains only two avoided requests in the combined trace. Do not attribute the other reductions to that flag or sum overlapping prompt/generation savings.

## Tracking incident and timing limitation

During final QA.csv validation, an unrelated live-app worker restart globally marked the still-live one-off execution as failed with “worker stopped while execution was active.” The experiment process and continued Langfuse answer observations were verified; no replacement or duplicate run was started. The original process completed all 36 questions, wrote its result artifact and restored its shared row to `completed`, with error cleared, at `2026-12-14T18:38:36.911677+00:00`. All four terminal runs have zero item, scoring and telemetry failures.

The service restart is an additional reason to interpret historical latency comparisons cautiously. No queue-ownership patch was mixed into the latency work. Unrelated edits in AGENTS.md and app/api/retrieval.py, and unrelated untracked notes, are excluded from this task's commits. Accepted agent/pipeline source remained unchanged during full validation.

## Recorded outcome

The controlled queue and final 90-question validation are complete. The first-pass citation instruction remains adopted by explicit user decision (`cf30d58`), and the prefilled-abstention skip remains adopted after its five-question test (`4a1a133`). Both are combined in `configs/lead1-final-combined.json`. All other implementation attempts are archived and absent from active source. The combined experiment improves average speed and scores but does **not** meet the per-question acceptance limits, so no default release or live deployment was made by this task.

## Adoption update — 2026-12-15

The user explicitly adopted citation instruction + abstention skip as the new default, v2.28. This later decision supersedes the earlier hold on releasing the combination; the measured regressions above remain documented. No other experimental change is included.

| Dataset | Configuration | Questions | Correctness | Mean latency | Citation support |
| --- | --- | ---: | ---: | ---: | ---: |
| Additional Questions | Baseline (v2.27) | 11 | 0.7879 | 26.77s | 0.7727 |
| Additional Questions | Citation instruction | 11 | 0.9220 | 26.38s | 0.8636 |
| Additional Questions | Citation instruction + abstention skip | 11 | 0.9045 | 24.21s | 0.9545 |
| set3 | Baseline (v2.27) | 15 | 0.9867 | 23.71s | 0.6000 |
| set3 | Citation instruction | 15 | 0.8729 | 24.82s | 0.7000 |
| set3 | Citation instruction + abstention skip | 15 | 0.9243 | 22.16s | 0.7000 |
| right-set-3 | Baseline (v2.27) | 28 | 0.9199 | 24.08s | 0.7857 |
| right-set-3 | Citation instruction | 28 | 0.9692 | 23.22s | 0.7857 |
| right-set-3 | Citation instruction + abstention skip | 28 | 0.9640 | 23.43s | 0.8036 |
| QA.csv | Baseline (v2.27) | 36 | 0.9567 | 18.07s | 0.6667 |
| QA.csv | Citation instruction | 36 | 0.9194 | 16.29s | 0.7500 |
| QA.csv | Citation instruction + abstention skip | 36 | 0.9762 | 16.55s | 0.7361 |
| All four datasets | Baseline (v2.27) | 90 | 0.9296 | 21.94s | 0.7056 |
| All four datasets | Citation instruction | 90 | 0.9275 | 21.10s | 0.7667 |
| All four datasets | Citation instruction + abstention skip | 90 | 0.9550 | 20.56s | 0.7778 |

Source: `results/2026-12-14-lead1-final-combined.json`. These are the saved full-dataset runs, including their original baselines; no new experiment was run for this release.

Release verification: all 60 pipeline, latency, settings, answer-settings and graph integration tests pass. The release test verifies that v2.28 matches the evaluated two-option configuration exactly and preserves the v2.27 release fingerprint.

## Findings from the adopted combination

- Across 90 questions in four datasets, mean latency fell from 21.94s to 20.56s (6.3%). Correctness rose from 0.9296 to 0.9550, and citation support rose from 0.7056 to 0.7778. These averages are weighted by question count.
- Citation instruction alone averaged 21.10s, correctness 0.9275 and citation support 0.7667. Adding the abstention skip produced a further observed 2.6% latency improvement, but the historical full runs do not isolate its causal effect.
- The combination was faster than the original baseline on every dataset. Quality gains were uneven: set3 correctness fell from 0.9867 to 0.9243, exceeding the allowed 0.05 mean drop. Four questions across the datasets exceeded the 0.1 individual correctness-drop limit against the original baseline.
- Synthesis calls fell from 22 in the baseline to 11 with citation instruction and 6 with the combination. The abstention skip actually triggered on only two questions; the remaining reduction cannot be attributed to that skip.
- Full-run latency comparisons use historical controls and include cache, model/retrieval variation and a documented service restart. They are observed results, not a repeated, warmed comparison that isolates each change.
- The user explicitly adopted citation instruction + abstention skip despite the documented regressions. Both are enabled in default pipeline v2.28; draft-preservation, concise-synthesis and the other rejected changes are excluded.
