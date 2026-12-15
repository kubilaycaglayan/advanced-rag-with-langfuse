# saving-the-unseen: five-question repeated comparison

Reviewed 2026-12-15. All 12 requested executions completed (60 answers), plus four supplementary combined executions (20 answers). Rechecked against the local experiment database and execution manifests: same dataset snapshot, evaluator identity, source fingerprint, pinned QA.csv version, refreshed answer caches, and intended settings; no recorded item, evaluation or telemetry failures. No new experiments were needed.

Pipeline v2.27; preserve_synthesis_draft and concise_synthesis tested separately and together, with all other experimental options off. This combined condition is different from the earlier Lead 1 combination of first-pass citations and abstention skipping.

| Condition | Correctness | Filtered answer latency | Change | Citation support |
| --- | ---: | ---: | ---: | ---: |
| baseline | 0.9967 | 12.49s | +0.0% | 0.7000 |
| preserve-draft | 0.9800 | 9.65s | -22.7% | 0.7000 |
| concise-rewrite | 0.9800 | 10.02s | -19.8% | 0.7000 |
| combined | 0.9867 | 10.07s | -19.4% | 0.5667 |

Quality averages retain all 15 requested answers per condition, including cold executions. Filtered latency retains 14/15 baseline, 12/15 preserve-draft, 14/15 concise-rewrite, and 10/15 combined observations, with equal weighting per question. Scores remain exactly as recorded.

## Timing and exclusions

Stored answer latency starts in run_agent and ends when the answer is prepared. Container/Python startup, dataset fetch, index setup and evaluator time are outside this metric. Lazy retrieval initialization and answering-model loading inside the question are included. The first-question scene-probe cost is retained.

Apply the same cold-model rule to every condition: if any answering request records load_ms > 1000, exclude that execution from warm latency only. Requested combined repeat 3 is affected: 97.876 seconds of total model loading across five answers; the mathematics answer alone includes 63.006 seconds of loading across its calls and takes 76.61 seconds overall. This is a model-loading issue inside answer timing, not proof that container startup inflated the answer metric. The cause of those reloads is not established.

For prompt warm-up exclusions, require repeat 1 to exceed the later median latency by 10%, prompt processing by 2x, later latency spread no more than 10%, identical call purposes, and prompt/output token totals within 10%. Keep genuine differences in calls or output work. Five individual observations qualify; all are preserved in the artifact. These small-sample filters are descriptive, not statistical proof of outliers.

| Condition | Raw mean, all requested | Warm mean before prompt filtering | Filtered mean |
| --- | ---: | ---: | ---: |
| baseline | 12.619s | 12.619s | 12.491s |
| preserve-draft | 10.015s | 10.015s | 9.653s |
| concise-rewrite | 10.111s | 10.111s | 10.016s |
| combined | 17.699s | 10.071s | 10.071s |

## Supplementary combined runs

All four additional executions carry repeat label 4; execution IDs distinguish them. Two have approximately 9.4-second model reloads, and two are warm. Extra warm mean is 11.793s; pooling all four warm combined executions gives 10.932s. All 20 extra answers average correctness 0.9850 and citation support 0.5500. Keep these separate from the originally requested three repeats; do not select only favorable extras.

## Answer and citation review

Read the distinct saved answers, their cited passages, and judge explanations. Several citation judgments are demonstrably unreliable:

- Mathematics: passages e7a45134 and 006896c0 explicitly provide the title, 1,200 pages, the bible-of-math description, memorization, carrying the book, and the Fermat/talisman explanation. Judges repeatedly deny details that are present, or demand that each passage independently support the entire answer. Recorded support of 0.0/0.5 is therefore not a dependable grounding verdict.
- Twin sister: dd7b76bf explicitly names the twin, and 04659a3d identifies the sister and says they are twins. Several 0.5 explanations contradict that evidence.
- Amazon question: the identical answer across conditions preserves the reported/legendary status of breast removal and cites the passage that explicitly states the alleged bow-drawing reason. The judge penalizes the qualification even though the answer preserves it. The Libya passage supports the reported location.
- Nickname: the core name, dislike, and newspaper origin are supported. Combined 0.5 explanations reject an origin link supported jointly by a0551c1d and ccb84143. However, some baseline and individual-change answers also invent or misattribute the speaker/listener (including a report to Harlander). Those extra claims are not established by the cited dialogue and are missed by 1.0 judgments.
- Medical condition: all conditions identify the requested condition. Preserve-draft gives the same concise supported answer in all three expanded repeats, without the earlier single-question duration problem. Concise-rewrite adds an unsupported January 2005 date in repeat 1, and asserts hospitalization/incapacity for more than two years in repeats 2/3; a first outing in two years does not establish that duration. Baseline repeat 1 and combined repeat 3 infer separate sequential stroke/haemorrhage events without the passages establishing two events. Some other baseline wording also strengthens a single supported outing into an exclusive transport restriction.

Do not replace the automatic scores with invented manual numbers. The combined citation-score decrease is partly evaluator error; real unsupported details also remain.

## Correctness guardrails and interpretation

| Question | Baseline mean | Preserve draft | Concise rewrite | Combined |
| --- | ---: | ---: | ---: | ---: |
| What medical condition leaves Lisbeth Salander's former guardian, Holger Palmgren, hospitalized? | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| What media nickname is given to Mikael Blomkvist that he intensely dislikes? | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| What is the name of Lisbeth Salander's estranged twin sister? | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| What academic mathematics book does Lisbeth Salander carry around and memorize? | 0.9833 | 0.9000 | 0.9000 | 0.9333 |
| Why did Amazon women allegedly cut off one of their breasts, and where did they live? | 1.0000 | 1.0000 | 1.0000 | 1.0000 |

Relative to the fresh control and the recorded historical 1.0 references, no individual correctness decline exceeds 0.1, and no set-mean decline exceeds 0.05. The mathematics score is exactly at the 0.1 individual limit for both independent changes. Passing numerical limits does not establish grounding.

Observed latency improves for both individual changes; combined does not improve on preserve-draft alone. Ordered conditions and different synthesis paths limit causal attribution: baseline has 8 synthesis calls across 15 answers; each individual condition has 9. The Amazon case never synthesizes, and most twin cases do not synthesize. Thus this set does not exercise each prompt change on every answer.

Before prompt filtering, warm baseline prompt processing averages 3.441s versus 1.623s / 1.605s / 1.848s for preserve-draft / concise / combined; generation averages 7.529s versus 6.770s / 6.915s / 6.595s. Much of the observed gain is prompt processing, so it cannot all be attributed to shorter rewrites. Fixed ordering and cache reuse remain confounders.

No new adoption, default-pipeline change, full-dataset expansion, or deployment is made from this review. Draft preservation is the strongest observed candidate in this set; concise and combined retain factual-support concerns.

Artifacts: results/saving-the-unseen-expanded-reviewed.json contains all 80 answers, passages, scores, timings and execution identities. results/saving-the-unseen-expanded-review.py.txt reproduces collection/filtering from the database and manifests. The original source patch and isolated checkout are retained.
