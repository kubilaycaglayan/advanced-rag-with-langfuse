# Controlled Experiment: Summary & Timeline Index Access (`v2.59`–`v2.63`)

**Date:** 2026-12-29  
**Baseline:** Released default `v2.51` (`qwen4:35b-a3b`, `pipeline-v2.51-595eb1ad`) — left untouched as default.  
**Plan:** [`docs/plans/2026-12-28-summary-timeline-index-access-experiment.md`](../../plans/2026-12-28-summary-timeline-index-access-experiment.md)

## 1. Root Cause & Motivation

In interactive trace `ed4dd46ca382d0278eccd4f7980c232d` (`v2.51`, `"What is this about?"`, 19.83s, 3 turns):
- `teacher_hierarchy_prefill_bundle` returned `status="empty"` because every token in `"What is this about?"` was filtered as a stopword (`q_words == set()`), and no corpus-level fallback existed.
- Neither **Teacher Hierarchical Summaries** (`hierarchy.json`) nor **Teacher Extracted Timeline Events** (`timeline-events.json`) had an agent tool in `tool_specs_for`, so when prefill missed, the agent could not query them.

Each proposed improvement was isolated behind its own corpus-agnostic opt-in boolean flag and evaluated as a separate draft pipeline (`v2.59`–`v2.63`) against speed and correctness gates.

## 2. Baselines (`v2.51`, `qwen4:35b-a3b`)

### Out-of-dataset warmed-up baseline (×2, `cache_mode="bypass"`)

| Question | Run | Trace ID | Latency | Tools | `teacher_hierarchy_lookup` | Result Quality |
|---|---|---|---|---|---|---|
| `What is this about?` | 1 | `ca6728904e2fb6ce1db27a42850d31d0` | 10.02s | 0 | `empty` | Incomplete (summarized 3 unrelated passages) |
| `What is this about?` | 2 | `7731c8b2105966aca7e2985c0b90d75a` | 8.63s | 0 | `empty` | Incomplete (summarized 3 unrelated passages) |
| **Mean** | — | — | **9.33s** | **0** | **0/2 hits** | **Fails corpus overview** |

### Existing `v2.51` Full-90 dataset baselines (2026-12-28)

| Dataset | Execution ID | Items | `answer_correctness_v2` | Citation Support | Mean Lat | Median Lat | P95 Lat | Mean TTFT | Mean Tools |
|---|---|---|---|---|---|---|---|---|---|
| `QA.csv` | `d316811d-2cde-4e11-8301-a2730e544a2f` | 36 | 0.9530 | 0.6806 | 9.074s | 7.93s | 16.75s | 6.384s | 1.89 |
| `Additional Questions` | `e079c396-448f-4766-a4c7-e4ce48ea281e` | 11 | 0.9364 | 0.8636 | 14.525s | 13.57s | 19.04s | 9.712s | 3.45 |
| `set3` | `f42ea54e-7686-45e4-a7a8-d31bb5a46d41` | 15 | 0.8156 | 0.7667 | 15.145s | 16.20s | 21.68s | 10.096s | 3.73 |
| `right-set-3` | `688aa5b8-065c-4638-b0d9-caf49aff3974` | 28 | 0.9314 | 0.7321 | 11.408s | 12.71s | 16.30s | 6.793s | 2.64 |
| **Total (90)** | — | **90** | **0.9213** | — | **11.478s** | **11.76s** | **18.74s** | **7.550s** | **2.62** |

## 3. Controlled Step-by-Step Draft Comparison (Gate A & Gate B)

Locked Gate B slice (all dataset items are multi-turn or low-scoring `v2.51` cases):
- **OOD Overview:** `What is this about?`
- **Overview Target 2:** `right-set-3` `87382e52` (`what is the sumary of the first book?`)
- **Chronology Target 1:** `Additional Questions` `2dc486ee` (`How did Mikael found who was in the photo...`)
- **Chronology Target 2:** `QA.csv` `2b47ac9a` (`How does Lisbeth Salander acquire her massive personal fortune?`)
- **Narrow Control 1:** `right-set-3` `b2919027` (`What Paolo Roberto was thinking when he was in a fight with Niederman?`)
- **Narrow Control 2:** `QA.csv` `f59e5c80` (`Who tried to shoot Mikael?`)

| Draft | Opt-in Flag(s) | OOD `"What is this about?"` (×2 mean) | `87382e52` (Book 1) | `2dc486ee` (Photo trace) | `2b47ac9a` (Fortune) | `b2919027` (Control 1) | `f59e5c80` (Control 2) | 5-Item Mean Score | 5-Item Mean Lat | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| `v2.51` (baseline) | *(none)* | Incomplete · 9.33s | 1.000 · 20.38s (4t) | 0.800 · 18.74s | 0.525 · 16.71s | 0.500 · 15.49s | 0.500 · 14.10s | **0.665** | **17.08s** | Baseline |
| **`v2.59` (Step 1)** | `teacher_hierarchy_broad_prefill` | **Complete · 6.56s (-30%)** | **1.000 · 9.96s (0t, -51%)** | 0.583* · 18.81s* | **1.000 · 15.84s** | **0.967 · 15.33s** | **0.500 · 12.31s** | **0.810 (+0.145)** | **14.45s (-2.63s)** | **WINNER — promoted to Full-90** |
| `v2.60` (Step 2) | `teacher_hierarchy_tool` | Incomplete · 6.18s (0 tool calls) | 1.000 · 14.35s (2t, called `get_summary`) | 0.600 · 18.65s | 0.000 · 15.29s | 1.000 · 12.92s | 0.500 · 14.54s | 0.620 (-0.045) | 15.15s (-1.93s) | Borderline — zero narrow misfires, tested in `v2.63` |
| `v2.61` (Step 3) | `teacher_events_broad_prefill` | — | 1.000 · 19.83s | 0.525 · 16.09s | 0.525 · 13.46s | 1.000 · 14.69s | 0.500 · 17.83s (+3.73s) | 0.710 (+0.045) | 16.38s (-0.70s) | Dropped — slower on narrow control 2, minor gain |
| `v2.62` (Step 4) | `teacher_events_tool` | — | 1.000 · 14.85s | 0.800 · 19.25s | 0.500 · 14.34s | 1.000 · 18.16s (+2.67s) | 0.500 · 15.76s (+1.66s) | 0.760 (+0.095) | 16.47s (-0.61s) | Dropped — `search_timeline` called 0/5 times, +1.7–2.7s overhead on controls |
| `v2.63` (Step 5) | `teacher_hierarchy_broad_prefill` + `teacher_hierarchy_tool` | Complete · 5.99s | 1.000 · 11.93s (0t) | 0.700 · 23.44s | 1.000 · 17.38s | 1.000 · 17.03s | 0.500 · 15.23s | 0.840 (+0.175) | 17.00s (-0.08s) | Dropped vs `v2.59` — `get_summary` called 0/5 times once broad prefill ran, adding +1.5–4.6s/item vs `v2.59` |

\* `v2.59` on `2dc486ee` was repeated 2× after scoping the corpus-overview fallback (`027e56e9...`: `0.85` / 19.74s; `d42828de...`: `0.30` / 17.87s; mean `0.575` / 18.81s; initial run `4fc512af...`: `0.45` / 21.35s).

### Key Controlled-Experiment Findings

1. **Broad & semantic hierarchy prefill (`v2.59`) delivers the real win**: It fixed `"What is this about?"` on Turn 1 in 6.56s mean (traces `4d0edeb7bd086d9e2edb08b633384507`, `117c01e8105c0e4fe714d83c76199949`) and cut `"what is the sumary of the first book?"` from 20.38s / 4 tools / 12.62s TTFT down to **9.96s / 0 tools / 2.59s TTFT** (`39e7e40638cc1ba84731bb4247962f69`).
2. **Adding extra tool schemas (`v2.60`, `v2.62`, `v2.63`) costs latency without adding value once prefill works**: On `v2.63`, `get_summary` was called 0/5 times because `v2.59`'s prefill already supplied the summaries, yet the extra tool schema + prompt line added **+2.55s** average latency across the 5-item slice compared to `v2.59` alone (17.00s vs 14.45s). Similarly, `search_timeline` (`v2.62`) was called 0/5 times while slowing both narrow controls.

### Draft Execution IDs (Gate B)

- `v2.59`: `c0519fd8-2489-44dc-abbc-ee0b91e59e63` (`right-set-3`), `31318cf0-1441-49a4-8b11-1c0e65594af8` + `bfb540b0-fa0...` + `3ec45afb-148...` (`Additional Questions`), `b19639b5-14db-4a0a-935e-3b6a013ab3df` (`QA.csv`)
- `v2.60`: `2c01bd57-f047-4009-9df5-726906f1823c`, `dd00e745-194f-4b0e-8ef6-cd5265a6073e`, `2e5a034d-77a6-410f-b52e-9cf13ecceba0`
- `v2.61`: `f3b0b4c4-39aa-4dfa-ba9e-6224a1646158`, `6695e716-eba1-4076-af1f-323478d87dae`, `e8984bb6-be35-4728-aa2a-1b0d29cfc8ed`
- `v2.62`: `e00d11e3-002f-4b40-9e27-591d788edf4d`, `73307421-b86f-4c9d-a032-29c71ca70f54`, `b3eae98d-a578-4116-b093-da936d3926e1`
- `v2.63`: `855da3ce-f695-485a-8cc3-e13c3d3071ed`, `edbf23e2-8050-4033-baab-8f3fe52dc20b`, `233e8d44-1f08-44cc-a220-771320ac01d4`

## 4. Gate C: Full-90 Validation on Winner `v2.59` vs `v2.51`

Ran all 4 Millennium datasets (90 items, `cache_mode="refresh"`, warmed up inside one container, logged to Langfuse):

| Dataset | `v2.59` Execution ID | Items | `v2.51` Score | **`v2.59` Score** | Score Δ | `v2.51` Mean Lat | **`v2.59` Mean Lat** | Lat Δ | `v2.51` TTFT | **`v2.59` TTFT** | `v2.51` Tools | **`v2.59` Tools** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `QA.csv` | `2e9c13a7-74dd-4a52-a176-83db16a37333` | 36 | 0.9530 | **0.9377** | -0.0153 | 9.074s | **8.685s** | -0.389s | 6.384s | **5.910s** | 1.89 | **1.53** |
| `Additional Questions` | `7678609b-1569-47dc-9c10-a66ccfb0ec1f` | 11 | 0.9364 | **0.8591** | -0.0773 | 14.525s | **14.315s** | -0.210s | 9.712s | **9.757s** | 3.45 | **3.55** |
| `set3` | `4f39b446-b10c-4cd2-9530-7d329dff8ca1` | 15 | 0.8156 | **0.9722** | **+0.1566** | 15.145s | **13.655s** | **-1.490s** | 10.096s | **8.356s** | 3.73 | **2.93** |
| `right-set-3` | `bec0ead7-3115-4b3c-8cd0-2f40d9f1ef2d` | 28 | 0.9314 | **0.9644** | **+0.0330** | 11.408s | **11.470s** | +0.062s | 6.793s | **6.672s** | 2.64 | **2.36** |
| **Total (90)** | — | **90** | **0.9213** | **0.9422** | **+0.0209** | **11.478s** | **11.068s** | **-0.410s (-3.6%)** | **7.550s** | **7.038s (-6.8%)** | **2.62** | **2.27 (-13.4%)** |

- **Median Latency (90):** `11.57s` vs `v2.51` `11.76s` (`-0.19s`)
- **Hierarchy Index Hit Rate (90):** `58/90` (`64.4%`) vs `v2.51` `46/90` (`51.1%`)
- **Failures:** `0/90`

## 5. Recommendation & Clean State

- **`v2.59` (`teacher_hierarchy_broad_prefill: true`) passes both correctness (`+0.0209` across all 90 items) and speed (`-3.6%` mean latency, `-6.8%` mean TTFT, `-13.4%` tool calls, `-30%` on `"What is this about?"`) gates** and is ready for promotion if approved.
- **Default pipeline remains `v2.51`** (`pipelines.sha256` and released entries untouched). All experimental variants remain `status: "draft"`.
