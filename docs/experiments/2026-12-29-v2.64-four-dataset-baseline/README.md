# Released `v2.64` Four-Dataset Baseline

**Date:** 2026-12-29  
**Pipeline:** Released default `v2.64` (`pipeline-v2.64-667b924d`, `pipeline_derived=false`, `qwen4:35b-a3b`, `num_ctx=16384`)  
**Git Revision:** `f2d4ef90ce844ecef20b2c6b95acc77f1613fdff`  
**Evaluator:** `answer_correctness_v2` + `citation_support_v1` (`qwen3:8b`)  
**Cache Mode:** `refresh` (all computations executed fresh; intermediate and approved answers refreshed in Redis)

## Warm-Up

Executed inside one single one-off `app` container immediately before running the 4 Langfuse experiments sequentially in the same Python process:

1. Agent model `qwen4:35b-a3b` (`num_ctx=16384`, `think=false`, `temperature=0`): warmed in `9.65s`.
2. Evaluator model `qwen3:8b` (`think=false`, `temperature=0`): warmed in `2.32s`.
3. In-process retrieval models (ONNX embedder, quantized reranker), semantic cache models, and index validation: `2.46s`.
4. End-to-end single warmup pipeline pass (`cache_mode="bypass"`, tracing disabled): `4.30s`.
5. Verified Ollama `/api/ps`: `[('qwen4:35b-a3b', 16384), ('qwen3:8b', 8192)]`.

## Four-Dataset Results

| Dataset | Execution ID | Langfuse Run ID | Items | Correctness (`v2`) | Citation Support | Mean Lat | Median Lat | P95 Lat | Mean TTFT | P50 TTFT | Mean Tools | Cache Approved | Failures / Eval / Telemetry |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `QA.csv` | `2e84be8e-252c-4a5d-b57e-11edc6af7c80` | `4e5a04a19fece9fb` | 36 | 0.9396 | 0.7222 | 8.661s | 7.925s | 18.883s | 5.978s | 5.749s | 1.58 | 34/36 | 0 / 0 / 0 |
| `Additional Questions` | `d0eeb8e3-ecd2-4373-b30c-725cb9331cc6` | `65e4cf61b567ade5` | 11 | 0.8591 | 0.8636 | 14.166s | 14.360s | 20.015s | 9.505s | 10.231s | 3.55 | 8/11 | 0 / 0 / 0 |
| `set3` | `db94d1f1-9ead-47e4-96a2-2b8975549f8d` | `93017fb3cb6a808b` | 15 | 0.9722 | 0.7333 | 13.321s | 12.680s | 20.706s | 8.243s | 8.144s | 2.93 | 14/15 | 0 / 0 / 0 |
| `right-set-3` | `93ab69eb-cf6b-48a5-a474-5f77371c0908` | `7cfc4fd70dafa8ac` | 28 | 0.9702 | 0.7857 | 11.432s | 11.695s | 17.902s | 6.582s | 6.990s | 2.57 | 27/28 | 0 / 0 / 0 |
| **Total (90)** | — | — | **90** | **0.9447** | **0.7611** | **10.973s** | **11.295s** | **19.524s** | **6.986s** | **7.129s** | **2.36** | **83/90** | **0 / 0 / 0** |

## Telemetry & Throughput Notes

- **Live TTFT coverage:** `89/90` measured via provider stream (`1/90` deterministic no-LLM shortcut in `QA.csv`, `0/90` buffered).
- **LLM calls & tokens:** `203` agent calls (`896,182` prompt tokens, `29,904` completion tokens).
- **Decode throughput (answer mean):** `51.90` tok/s (`QA.csv`), `51.66` tok/s (`Additional Questions`), `51.33` tok/s (`set3`), `51.54` tok/s (`right-set-3`).
- **Langfuse run URLs:**
  - `QA.csv`: `http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/4e5a04a19fece9fb`
  - `Additional Questions`: `http://127.0.0.1:28420/project/millenium/datasets/cmv892lbn0005mj7u0q074bua/runs/65e4cf61b567ade5`
  - `set3`: `http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/93017fb3cb6a808b`
  - `right-set-3`: `http://127.0.0.1:28420/project/millenium/datasets/cmvcgsorw0005mj7tu0turtdo/runs/7cfc4fd70dafa8ac`
