# Stage 1 — `qwen3:4b-instruct-2507-q4_K_M` RAG baseline

Released pipeline `v2.34` with only the answering model overridden. Query transform and both judges stayed on `qwen3:8b`. Answer and intermediate caches were bypassed. Each dataset had an excluded one-question warm-up. The run used the repaired-corpus index `millennium_books_59b17360dd15df4153a1` (5525 passages).

| Dataset | Items | Correctness | Citation support | Mean latency | Failures (item/evaluation/telemetry) |
|---|---:|---:|---:|---:|---|
| QA.csv | 36/36 | 0.6289 | 0.7639 | 2.48s | 0/0/0 |
| Additional Questions | 11/11 | 0.5409 | 0.6364 | 3.74s | 0/0/0 |
| set3 | 15/15 | 0.4997 | 0.7667 | 3.98s | 0/0/0 |
| right-set-3 | 28/28 | 0.6022 | 0.6607 | 4.33s | 0/0/0 |
| **All datasets** | **90/90** | **0.5883** | **0.7167** | **3.46s** | **0/0/0** |

There were 4 abstentions and 43 answers with automatic correctness below 0.90. All 90 Langfuse traces were verified through `/api/public/v2/observations`. Warm-ups are excluded from the totals. Full per-item metrics are in `stage1-4b-baseline-summary.json`. Execution artifacts remain under `data/millennium/executions/<execution_id>/`.

| Dataset | Execution ID | Langfuse |
|---|---|---|
| QA.csv | `371853a5-a7b7-4219-83b7-cb56cb5d2589` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/6f76f2846ab6cdfa) |
| Additional Questions | `a87afa2e-7e69-4125-a95f-2dc63243ea7e` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv892lbn0005mj7u0q074bua/runs/3647c204c28dbeca) |
| set3 | `e3a8cd81-92b1-417f-81b1-c3470a644267` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/41eeacfeca1ddb99) |
| right-set-3 | `98c47e89-de66-4467-b46a-13367843cfea` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmvcgsorw0005mj7tu0turtdo/runs/741e00dcb363205f) |

The QA.csv execution recorded git revision `9fd4dd95`; the later three datasets recorded `392782b8`. Both manifests share source fingerprint `c657a78e1cdf7b366587dc173e36fb3848ea2d3d5b85c477f5b0148b637a33d7`.
