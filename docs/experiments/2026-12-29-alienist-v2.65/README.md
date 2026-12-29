# Alienist `set-1` Frozen Baseline Experiment: `v2.65` (`qwen4:35b-a3b`)

**Date:** 2026-12-29  
**Pipeline:** Released default `v2.65` (`pipeline-v2.65-6c50a891`, `pipeline_derived=false`, `qwen4:35b-a3b`, `num_ctx=16384`, `think=false`)  
**Corpus / Dataset:** `thealienist` / `set-1`, version `2026-10-22T08:23:48.493000+00:00` (14 items), collection `thealienist_books_036190559990bc1ffe47`  
**Cache Mode:** `bypass` during each run, followed by gated post-run Redis answer-cache promotion (`answer_correctness_v2 >= 0.90`)  
**Evaluators:** `answer_correctness_v2`, `citation_support_v1`, TTFT, throughput (`qwen3:8b`), plus retrieval (`corpora/thealienist/retrieval-qrels.v2-036190559990bc1ffe47.json`) and Faith/Rel (`qwen3:8b`) on the median run.

## Best-of-3 Reproducibility Runs

Each run warmed Ollama (`qwen4:35b-a3b` at `16384`, `qwen3:8b` at `8192`), validated the Alienist index, and ran one untimed warm-up question (`Who is Laszlo Kreizler?`) inside a one-off `app-thealienist` container before executing `set-1`:

| Run | Variant Label | Execution ID | Langfuse Run ID | Items | Correctness (`v2`) | Citation Support | Mean Lat | P50 Lat | Mean TTFT | Mean Tools | `>= 0.90` | Failures / Eval / Telemetry |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Run 1 (Median — archived)** | `qwen4--v2.65--frozen-baseline--set-1` | `5d96c75c-990f-4f63-b748-e821f2deae26` | `8fd02309b189d602` | 14 | **0.9643** | **0.8929** | **12.983s** | 13.880s | **8.342s** | 3.21 | 13/14 | 0 / 0 / 0 |
| Run 2 | `qwen4--v2.65--frozen-baseline--set-1-repeat` | `7860e79d-6e11-45a3-a54f-d3d40fe670b5` | `ffc601750fa1483f` | 14 | 0.8571 | 0.8929 | 13.044s | 14.625s | 8.827s | 3.29 | 12/14 | 0 / 0 / 0 |
| Run 3 (Tie-breaker) | `qwen4--v2.65--frozen-baseline--set-1-run3` | `84e52b9a-f1f6-46bc-bea0-9b738597ddcb` | `bbfe31cbb1819fc6` | 14 | 1.0000 | 0.9286 | 12.848s | 13.075s | 8.360s | 3.21 | 14/14 | 0 / 0 / 0 |

## Archived Median Run (Run 1) Quality Metrics

- **Archive rank:** **#1** in `docs/archive/best-performing-versions.md` (`Corpora: The Alienist (held-out test set)` / `Dataset: set-1`).
- **Retrieval & Answer Quality (`v2.65-set-1-full.json`):** `P5 = 0.09 (11/14)`, `SetP = 0.07 (14/14)`, `CtxR = 0.52 (14/14)`, `Faith = 1.00 (13/14)`, `Rel = 1.00 (14/14)`.
- **Redis cache:** All 14/14 passing items from the clean tie-breaker run (`answer_correctness_v2 >= 0.90`, `0` write failures) are cached under `pipeline-v2.65-6c50a891`.

## Langfuse Run URLs

- Run 1 (median): `http://127.0.0.1:28420/project/cmvj9vofj001jmj7t7ng23o63/datasets/cmvj9y4060029mj7t4s82us89/runs/8fd02309b189d602`
- Run 2: `http://127.0.0.1:28420/project/cmvj9vofj001jmj7t7ng23o63/datasets/cmvj9y4060029mj7t4s82us89/runs/ffc601750fa1483f`
- Run 3: `http://127.0.0.1:28420/project/cmvj9vofj001jmj7t7ng23o63/datasets/cmvj9y4060029mj7t4s82us89/runs/bbfe31cbb1819fc6`
