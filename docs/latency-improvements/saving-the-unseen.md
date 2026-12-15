# saving-the-unseen

Question: What medical condition leaves Lisbeth Salander's former guardian, Holger Palmgren, hospitalized?

Dataset: QA.csv, version `2026-12-09T20:35:17.048000+00:00`, item `e6604c3c-f0f8-59a9-aaa5-08af5cfc4c32`.

Executed exactly three baseline runs, then three draft-preserving runs, then three concise-rewriting runs, sequentially. Pipeline v2.27; all other experimental options off. Fresh answer-cache refresh on every run. Same dataset snapshot and evaluator identity for all nine; every run performed one synthesis call and completed without item/evaluation/telemetry failures. No extra questions, five-question expansion, adoption or deployment was performed.

Both archived implementations were restored in a separate local checkout (`/tmp/millenium-saving-the-unseen-b1ujmo28`) from source commit `1cd11cfcdb7d460e15a1e70430c6257944791d17`. Main-workspace pipeline source was not modified. All 56 restored-feature and existing checks pass. The source patch and runner are archived beside the result artifact.

## Outlier-filtered results

Following the user request to discard outliers, exclude the first run of every condition as its one-time warm-up spike. Prompt-processing totals demonstrate the transient: baseline 5.174s then 0.943/0.923s; preserve-draft 2.810s then 0.923/0.905s; concise-rewrite 2.673s then 0.905/0.938s. This is a symmetric warm-up exclusion, not a statistically established population-outlier claim from only three observations. All nine raw runs remain in the artifact. Two runs per condition remain; no trials were excluded based on correctness or citation score.

| Condition | Retained latency runs | Mean latency | Correctness | Automatic citation support |
| --- | --- | ---: | ---: | ---: |
| baseline | 14.58s, 14.31s | 14.45s | 1.0000 | 1.0000 |
| preserve-draft | 11.63s, 11.63s | 11.63s | 1.0000 | 0.5000 |
| concise-rewrite | 10.45s, 10.58s | 10.52s | 1.0000 | 0.5000 |

Excluded first timings: baseline 29.42s; preserve-draft 13.48s; concise-rewrite 12.21s.

## Every raw trial

| Condition | Repeat | Latency | Correctness | Citation support | Excluded as warm-up | Run | Execution |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| baseline | 1 | 29.42s | 1.0000 | 1.0000 | True | `0814d5a4d025654d` | `fd4e04d0-cae9-4988-be18-3534cd9f0ac4` |
| baseline | 2 | 14.58s | 1.0000 | 1.0000 | False | `de8978bb67048dc3` | `ae6a3e43-c3b1-4475-b902-08dc366cc785` |
| baseline | 3 | 14.31s | 1.0000 | 1.0000 | False | `744fe53acc81079f` | `61fac447-286e-42d4-8863-51be4f66ddcc` |
| preserve-draft | 1 | 13.48s | 1.0000 | 0.5000 | True | `1503c78808feceaf` | `cb1ab9af-3965-4873-b7f9-5a88b6bd2f68` |
| preserve-draft | 2 | 11.63s | 1.0000 | 0.5000 | False | `39cb1916177081c8` | `09c96635-8044-431a-a460-f8811ba64122` |
| preserve-draft | 3 | 11.63s | 1.0000 | 0.5000 | False | `e0c4917cdd7fcd40` | `9bcae956-762a-47bb-97e5-8adf80a6f3e6` |
| concise-rewrite | 1 | 12.21s | 1.0000 | 0.5000 | True | `a61a8d0616333e0a` | `6326f6c4-c0fc-413c-a55c-9857ce6ef1b9` |
| concise-rewrite | 2 | 10.45s | 1.0000 | 0.5000 | False | `d6e75b9085dd4aae` | `7177286b-5f14-43a5-a379-900aa4b0b4a5` |
| concise-rewrite | 3 | 10.58s | 1.0000 | 0.5000 | False | `ba0a2526dbc8886d` | `57827b37-c4d9-4741-b25f-efce70564181` |

## Citation-support review

All three baselines infer separate sequential stroke/haemorrhage events without the cited passages establishing that chronology; automatic 1.0 therefore remains too generous. Unlike the previous baselines, these rerun baselines do not explicitly assert a two-year rehabilitation residence.

All three add an unestablished confinement/hospitalization duration and the stronger claim that he could leave his rehabilitation home only once. A first outing in over two years does not establish the exact care-setting duration or that restriction. Partial support is reasonable.

All three explicitly assert over two years at the rehabilitation home. The cited first-outing passage does not establish that residence duration. Partial support is reasonable.

Automatic 1.0 versus 0.5 is not an independently calibrated half-point quality difference. Baselines also have a support problem, while these reruns of both variants add specific unsupported duration/restriction claims.

All nine cited the same three passages: `02b6ed87`, `06da1e44`, `1a111360`. The third says “first outing in more than two years”; it does not explicitly give rehabilitation-residence duration. The first two passages do not independently establish two separate medical events. Scores were retained exactly as recorded; no rescoring or manual numeric replacement was performed.

Results apply to this one repeated question and ordered run conditions; they do not establish broad performance or answer-quality improvements. The filtered means improve by 19.5% and 27.2%, respectively. Full answers, cited text, judgments, timings, source information and all run identities: `results/saving-the-unseen.json`.

## Five-question follow-up

The subsequent three-repeat comparisons and four additional combined runs are reviewed in `saving-the-unseen-expanded.md`; full evidence is in `results/saving-the-unseen-expanded-reviewed.json`. The single-question findings above remain historical and are not the expanded results.
