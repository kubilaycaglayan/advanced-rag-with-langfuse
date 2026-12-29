# Four-Dataset Frozen Baseline Experiment: `v2.65` (`qwen4:35b-a3b`)

**Date:** 2026-12-29  
**Status:** Completed (`82/90` passing answers promoted to Redis cache for `pipeline-v2.65-4e6d1d21` on user approval; `8` below `0.90` skipped; `0` write failures).

## Configuration

| Field | Value |
|---|---|
| Pipeline | `v2.65` (released default, `pipeline_derived=false`, `pipeline-v2.65-4e6d1d21`) |
| Local model | `qwen4:35b-a3b` (`provider=ollama`, `num_ctx=16384`, `think=false`) |
| Evaluators | `answer_correctness_v2` + `citation_support_v1` (`qwen3:8b`), TTFT, throughput |
| Experiment cache mode | `bypass` (no Redis reads or writes during execution) |
| Post-run cache refresh | Gated on all 4 runs completing with `0` item/eval/telemetry failures, storing items with `answer_correctness_v2 >= 0.90` under `pipeline-v2.65-4e6d1d21` |

## Warm-Up

Executed in the same one-off `app` container immediately before the 4 runs:

1. Agent model `qwen4:35b-a3b` (`num_ctx=16384`, `think=false`, `temperature=0`): `0.195s`.
2. Evaluator model `qwen3:8b` (`num_ctx=8192`, `think=false`, `temperature=0`): `0.100s`.
3. Index validation and semantic-cache context load: `0.608s`.
4. Single end-to-end warm-up question (`Who is Lisbeth Salander's father?`): `10.082s`.
5. Ollama `/api/ps` verified resident: `qwen4:35b-a3b` (`16384`), `qwen3:8b` (`8192`).

## Four-Dataset Results

| Dataset | Variant Label | Execution ID | Status | Items | Correctness (`v2`) | Citation Support | Mean Lat | P50 Lat | Mean TTFT | Mean Tools | `>= 0.90` | Failures / Eval / Telemetry |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `QA.csv` | `qwen4--v2.65--frozen-baseline--qa` | `680975f4-5b1f-4f50-8441-26df0099a596` | `partial` | 36 | 0.9407 | 0.7143 (35/36) | 8.564s | 7.350s | 5.845s | 1.56 | 34/36 | 0 / 1 / 0 |
| `Additional Questions` | `qwen4--v2.65--frozen-baseline--additional` | `7974d6ca-ab11-4709-afc0-305af498702d` | `completed` | 11 | 0.7864 | 0.7273 (11/11) | 13.128s | 14.670s | 8.299s | 3.18 | 7/11 | 0 / 0 / 0 |
| `set3` | `qwen4--v2.65--frozen-baseline--set3` | `8b7e645b-73f6-4660-a206-677f6a8301f4` | `completed` | 15 | 0.8639 | 0.6667 (15/15) | 14.103s | 13.320s | 9.047s | 3.73 | 13/15 | 0 / 0 / 0 |
| `right-set-3` | `qwen4--v2.65--frozen-baseline--right-set-3` | `41d9028b-409b-4098-baeb-da76e865b8c0` | `completed` | 28 | 0.9877 | 0.7679 (28/28) | 11.451s | 12.060s | 6.621s | 2.46 | 28/28 | 0 / 0 / 0 |
| **Total (90)** | — | — | **3/4 completed** | **90** | **0.9237** | **0.7247 (89/90)** | **10.943s** | **11.375s** | **6.917s** | **2.40** | **82/90** | **0 / 1 / 0** |

## Gate & Evaluator Notes

- `QA.csv` item `02ad392b-b200-58ce-a96d-f7cd57a5a252` (*"What academic mathematics book does Lisbeth Salander carry around and memorize?"*) scored `0.90` on `answer_correctness_v2`, but recorded `citation_support_v1_error`, setting `evaluation_failure_count=1` and `status="partial"`.
- Because the run-level health gate requires all 4 runs to finish with `0` evaluation failures, automatic post-run cache refresh was initially withheld. After user approval, all `82/90` passing answers (`answer_correctness_v2 >= 0.90`: `34` from `QA.csv`, `7` from `Additional Questions`, `13` from `set3`, `28` from `right-set-3`; `8` below gate skipped; `0` write failures) were promoted to Redis under `pipeline-v2.65-4e6d1d21` (`v2.65` now holds `86` total approved entries in Redis).
- Full machine-readable output: `docs/experiments/2026-12-29-v2.65-qwen4-four-datasets/summary.json`.

## Langfuse Run URLs

- `QA.csv`: `http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/aa3fb343f039fbbe`
- `Additional Questions`: `http://127.0.0.1:28420/project/millenium/datasets/cmv892lbn0005mj7u0q074bua/runs/2a12e62f66478fe6`
- `set3`: `http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/c62b1455f16ca220`
- `right-set-3`: `http://127.0.0.1:28420/project/millenium/datasets/cmvcgsorw0005mj7tu0turtdo/runs/d9332ea162e71dd4`
