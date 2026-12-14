# Lead 1: full validation across four datasets

Date: 2026-12-14

The user explicitly authorized full runs on all four datasets after the five-question expansion. This authorization supersedes the earlier instruction to defer full-dataset testing. The tested candidate is unchanged: `v2.27` with `first_pass_citations=true`, configured by `docs/latency-improvements/configs/lead1-first-pass-citations.json`. It remains opt-in; no deployment or default change is part of these experiments.

Runs execute sequentially, with question concurrency 1, in one-off app containers with the repository/Git mounts and safe-directory configuration. Answers are freshly generated using cache refresh and scored with the configured correctness and citation-support evaluators. Each dataset is pinned to the same version as its saved, unmodified `v2.27` baseline. Comparisons below use those historical baselines; there are no fresh full control runs, and model-server/cache state is not reset, so latency differences are observational rather than isolated causal estimates.

Completed: 4 of 4 datasets; 90 of 90 questions.

| Dataset | Questions | Baseline latency | Candidate latency | Speed change | Correctness, before → after | Citation support, before → after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Additional Questions | 11 | 26.77s | 26.38s | 1.4% faster | 0.7879 → 0.9220 | 0.7727 → 0.8636 |
| set3 | 15 | 23.71s | 24.82s | 4.7% slower | 0.9867 → 0.8729 | 0.6000 → 0.7000 |
| right-set-3 | 28 | 24.08s | 23.22s | 3.6% faster | 0.9199 → 0.9692 | 0.7857 → 0.7857 |
| QA.csv | 36 | 18.07s | 16.29s | 9.8% faster | 0.9567 → 0.9194 | 0.6667 → 0.7500 |

## Provenance and checks

| Dataset | Dataset version | Baseline run | Candidate run | Candidate execution |
| --- | --- | --- | --- | --- |
| Additional Questions | 2026-11-30T11:07:56.984000+00:00 | `c07b7be21a9d0bcc` | `e53c88d01a14514e` | `ff1d08b6-8095-4a4e-8eed-e34052a17c51` |
| set3 | 2026-11-30T14:14:59.843000+00:00 | `f9f826532bf97e8c` | `35ae8d1a9417d073` | `b8bb6f40-198e-4823-9457-3a166be416e7` |
| right-set-3 | 2026-11-30T14:23:35.216000+00:00 | `2b81b56d14915ba7` | `66bd36f22515765a` | `89459add-0f3c-4c1a-a3dc-1f45c5d112e5` |
| QA.csv | 2026-12-09T20:35:17.048000+00:00 | `950344a03eab176d` | `4c2b76c2e2e0e5de` | `f67d86c6-7ab4-4ce4-94d6-fb89a89fdf07` |

## Per-dataset findings

### Additional Questions

Dataset snapshot matches: True. Evaluator identity matches: True. Failed items: 0; evaluation failures: 0; telemetry failures: 0.

Median latency: 24.55s → 28.90s; p95 (nearest rank): 59.16s → 36.30s. Model calls per question: 4.09 → 4.18. Synthesis calls: 1 → 1; total synthesis time: 11.83s → 6.21s.

Mean prompt processing: 8.35s → 9.34s; generation: 14.99s → 13.78s; generated tokens: 707.6 → 635.3. These overlap synthesis costs; do not add them as independent savings.

Correctness guardrails: individual ≤0.1 drop PASS; dataset mean ≤0.05 drop PASS. Mean correctness change: +0.1341.

### set3

Dataset snapshot matches: True. Evaluator identity matches: True. Failed items: 0; evaluation failures: 0; telemetry failures: 0.

Median latency: 22.05s → 25.63s; p95 (nearest rank): 35.06s → 49.56s. Model calls per question: 3.93 → 4.07. Synthesis calls: 0 → 1; total synthesis time: 0.00s → 15.65s.

Mean prompt processing: 8.35s → 9.11s; generation: 13.65s → 13.63s; generated tokens: 638.6 → 639.2. These overlap synthesis costs; do not add them as independent savings.

Correctness guardrails: individual ≤0.1 drop FAIL; dataset mean ≤0.05 drop FAIL. Mean correctness change: -0.1138.

Questions exceeding the individual correctness limit:

| Question | Baseline | Candidate | Change |
| --- | ---: | ---: | ---: |
| Who are the top 10 most important characters? | 1.0000 | 0.5000 | -0.5000 |
| Why Mikael agreed to work for Henrik? | 1.0000 | 0.0500 | -0.9500 |
| How Salander survived with a bullet in the head? | 0.9750 | 0.7250 | -0.2500 |

### right-set-3

Dataset snapshot matches: True. Evaluator identity matches: True. Failed items: 0; evaluation failures: 0; telemetry failures: 0.

Median latency: 22.76s → 22.56s; p95 (nearest rank): 50.04s → 44.41s. Model calls per question: 3.82 → 3.79. Synthesis calls: 9 → 4; total synthesis time: 80.06s → 38.30s.

Mean prompt processing: 8.47s → 8.19s; generation: 13.79s → 13.08s; generated tokens: 652.6 → 618.9. These overlap synthesis costs; do not add them as independent savings.

Correctness guardrails: individual ≤0.1 drop PASS; dataset mean ≤0.05 drop PASS. Mean correctness change: +0.0493.

### QA.csv

Dataset snapshot matches: True. Evaluator identity matches: True. Failed items: 0; evaluation failures: 0; telemetry failures: 0.

Median latency: 16.49s → 14.46s; p95 (nearest rank): 34.14s → 32.80s. Model calls per question: 3.50 → 3.25. Synthesis calls: 12 → 5; total synthesis time: 75.88s → 17.99s.

Mean prompt processing: 6.65s → 5.89s; generation: 9.92s → 8.82s; generated tokens: 471.3 → 417.3. These overlap synthesis costs; do not add them as independent savings.

Correctness guardrails: individual ≤0.1 drop FAIL; dataset mean ≤0.05 drop PASS. Mean correctness change: -0.0373.

Questions exceeding the individual correctness limit:

| Question | Baseline | Candidate | Change |
| --- | ---: | ---: | ---: |
| Who tried to shoot Mikael? | 1.0000 | 0.7500 | -0.2500 |
| Who shoots and kills Alexander Zalachenko in Sahlgrenska Hospital? | 0.9667 | 0.0000 | -0.9667 |

## Status

All four runs are complete. The candidate fails acceptance: `set3` violates both correctness guardrails and `QA.csv` violates the individual-question guardrail. Keep the candidate off by default; do not release or compound it as a confirmed improvement. All item-level comparisons and candidate evaluator explanations are in `docs/latency-improvements/results/2026-12-14-lead1-four-datasets.json`. The earlier 51 passing code/settings tests cover the unchanged implementation; these runs add experimental evidence.


## Overall result and answer review

Across all 90 questions (weighted by question count), mean answer latency is **21.94s → 21.10s**, a **3.8%** improvement. Mean correctness is **0.9296 → 0.9275**, and citation support is **0.7056 → 0.7667**. Synthesis calls fall from **22 to 11**, while mean total model calls fall only from **3.74 to 3.67**. Avoiding some rewrites did not produce a large overall speed improvement: other model work and retrieval paths changed as well. The aggregate correctness average hides five individual regressions beyond the 0.1 limit.

Manual review of the failed questions:

| Dataset | Question | Finding |
| --- | --- | --- |
| set3 | Who are the top 10 most important characters? | The candidate's synthesis uses a narrow slice of passages and substitutes peripheral characters for several central characters. It does not preserve the baseline's breadth. |
| set3 | Why Mikael agreed to work for Henrik? | The candidate explains Henrik's wish to solve the disappearance, but misses Mikael's incentive: promised information about Wennerström. This is a clear answer failure, not merely a formatting difference. |
| set3 | How Salander survived with a bullet in the head? | The candidate explains trajectory, blood vessels and surgery, but scores lower on completeness. Some judge criticisms are questionable: the answer explicitly mentions Zalachenko's gunshot and Blomkvist finding her. Keep the recorded regression; do not claim every judge criticism is verified. |
| QA.csv | Who tried to shoot Mikael? | The candidate describes the rifle attacker as unidentified, missing the reference's identification of Martin Vanger, although it correctly identifies Miro Nikolich in the other incident. |
| QA.csv | Who shoots and kills Alexander Zalachenko in Sahlgrenska Hospital? | The candidate incorrectly names Ronald Niedermann and invents a distinction between an official cover story and the true killer. The baseline correctly names Evert Gullberg. This is a severe factual regression. |

The correctness/evaluator scores remain the reported measurements, not independently verified truth. The clear motivation and killer-identity failures are sufficient to reject this candidate even if the questionable bullet-wound deductions were disregarded. No additional code changes were made or full control runs launched during this validation.

The initial scene probe and index prefill remain active, with additional tools available under the original pipeline settings. These runs do not instrument underlying index accesses; reductions in model calls or tool counts must not be presented as proof of better index quality or index usefulness. That observability remains Lead 3 work.

A next implementation should be tested first on one of the failed questions, preserving complete question coverage and checking that apparent cover-story reasoning is actually supported, before gradual expansion. These results do not authorize adopting this candidate by default.


## User adoption decision

After reviewing the full results, the user explicitly adopted the first-pass citation change and confirmed its inclusion in the final combined version, with the five known regressions retained in the record. This overrides the earlier recommendation not to adopt; it does not change the recorded experimental scores. Keep the option separate while testing remaining candidates independently. Default-pipeline integration is deferred to the final combined stage. The user requested a separate code-and-documentation commit for every adopted change.
