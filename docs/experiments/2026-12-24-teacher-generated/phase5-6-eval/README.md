# Phase 5 & Phase 6 — Teacher-Generated RAG Wiring & Speed/Score Evaluation

**Last updated:** 2026-12-25 23:25 UTC  
**Target bar:** Protect **`>0.90` correctness** (and **`>=0.75` citation support**) while beating `docs/archive/best-performing-versions.md` latency (**`<10s`** = 🟢, stretch **`3–4s`** = 🎄) with **`$0` further OpenAI spend** (`$1.13` locked from Phase 4.5).  
**Control baselines (full 90/90, `v2.34` untouched):**
- `v2.34` + `qwen4:35b-a3b`: `0.9005` correctness @ `13.28s`
- `v2.34` + `qwen3:4b-instruct-2507-q4_K_M`: `0.5883` correctness @ `3.46s` (on `subset12` hardest screening items: `0.0542`)

---

## Stage A & Wave 1 — 12-Item Hard Diagnostic Sweep (`subset12`)

All runs executed strictly sequentially on GPU with cache bypass and 1 excluded warm-up (`run_ab_eval.py`, clean commit `c483cc1`). Rows achieving **`correctness > 0.90` AND `latency < 10s`** are marked **🟢**.

### Wave 1 — Single-Index Switches (`v2.34` Control + `v2.35`–`v2.38`)

| Wave / Variant | Model | Teacher Indexes | Status | Questions | Correctness | Citation (`v1`) | Latency | QA.csv (4) | Add. Q (2) | set3 (2) | right-set-3 (4) |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v2.34` Control | `qwen4:35b-a3b` | None (Legacy) | Done | 12 | `0.9094` | `0.6250` | `17.26s` | `0.750` | `1.000` | `0.981` | `0.988` |
| `v2.35` Entity only | `qwen4:35b-a3b` | Entity (open) | Done | 12 | **`0.9875`** | `0.6667` | `16.26s` | `0.988` | `1.000` | `1.000` | `0.975` |
| `v2.36` Scenes only | `qwen4:35b-a3b` | Teacher Scenes | Done | 12 | `0.8271` | `0.5833` | `16.04s` | `0.738` | `0.500` | `0.988` | `1.000` |
| `v2.37` Events only | `qwen4:35b-a3b` | Extracted Events | Done | 12 | **`0.9799`** | `0.6250` | `16.28s` | `0.963` | `1.000` | `0.988` | `0.983` |
| `v2.38` Hierarchy only | `qwen4:35b-a3b` | Hierarchical Summaries | Done | 12 | **`0.9917`** | **`0.7500`** | `16.86s` | `0.981` | `1.000` | `0.988` | `1.000` |
| `v2.35` Entity only | `qwen3-4b:cpt-dpo` | Entity (open) | Done | 12 | `0.7889` | `0.5417` | `6.39s` | `0.669` | `0.500` | `0.963` | `0.967` |
| `v2.36` Scenes only | `qwen3-4b:cpt-dpo` | Teacher Scenes | Done | 12 | `0.4073` | `0.6250` | `4.36s` | `0.487` | `0.000` | `0.469` | `0.500` |
| `v2.37` Events only | `qwen3-4b:cpt-dpo` | Extracted Events | Done | 12 | `0.4490` | `0.4167` | `4.88s` | `0.631` | `0.000` | `0.481` | `0.475` |
| `v2.38` Hierarchy only | `qwen3-4b:cpt-dpo` | Hierarchical Summaries | Done | 12 | `0.4420` | `0.4583` | `4.28s` | `0.606` | `0.450` | `0.256` | `0.367` |

### Stage A — All-4 Combined Model Sweep (`v2.39`–`v2.45`)

| Variant | Model | Tools | Status | Questions | Correctness | Citation (`v1`) | Latency | QA.csv (4) | Add. Q (2) | set3 (2) | right-set-3 (4) |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v2.34` + entity-only | `qwen3:4b` | Closed | Done | 12 | `0.5580` | `0.5833` | `4.84s` | `0.425` | `0.500` | `0.981` | `0.508` |
| `v2.39` All-4 | `qwen4:35b-a3b` | Open (8) | Done | 12 | **`0.9903`** | `0.6250` | `16.52s` | `0.975` | `1.000` | `1.000` | `0.996` |
| `v2.40` All-4 | `qwen4:35b-a3b` | Compact (6) | Done | 12 | **`0.9667`** | `0.7083` | `15.68s` | `0.925` | `1.000` | `1.000` | `0.975` |
| `v2.41` All-4 | `qwen3:8b` | Open (8) | Done | 12 | `0.7625` | `0.3750` | `10.00s` | `0.944` | `0.725` | `0.963` | `0.500` |
| `v2.42` All-4 | `qwen3:4b` | Open (8) | Done | 12 | `0.6931` | `0.5417` | `5.97s` | `0.375` | `1.000` | `0.975` | `0.717` |
| **🟢 `v2.43` All-4** | `qwen3-4b:cpt-dpo` | Open (8) | **🟢 Done** | 12 | **`0.9385`** | `0.5833` | **`7.45s`** | `0.969` | `1.000` | `0.994` | `0.850` |
| `v2.44` All-4 | `qwen3:1.7b` | Open (8) | Done | 12 | `0.8396` | `0.5000` | `4.88s` | `0.769` | `0.950` | `0.975` | `0.787` |
| `v2.45` All-4 | `qwen3-1.7b:cpt` | Open (8) | Done | 12 | `0.6816` | `0.3333` | `3.14s` | `0.956` | `0.500` | `0.969` | `0.354` |

### Key Stage A + Wave 1 Evidence Driving Wave 4 (`v2.46`–`v2.49`)

1. **Three indexes lift strongly; Teacher Scenes hurt vs Legacy Scenes:** On `35B`, Hierarchical Summaries (`v2.38`, `0.9917` @ `0.750` citation), Entity Cards (`v2.35`, `0.9875`), and Extracted Events (`v2.37`, `0.9799`) each beat the `v2.34` Legacy control (`0.9094`) by `+0.070–0.082`, while replacing Legacy scenes with coarser Teacher Scenes (`v2.36`) dropped correctness to `0.8271` (`-0.0823`). On `CPT-4b`, Entity Cards (`0.7889`) is the strongest single index, while combining Entity + Events + Hierarchy creates huge cross-dataset synergy (`0.9385`).
2. **MoE vs dense speed:** `qwen4:35b-a3b` (3B active MoE) is faster on Turn 1 (`5.47–6.62s`) than dense `qwen3:8b` (`6.82–9.97s`). Its `15.68–16.52s` mean came from 5-turn tail spirals and Turn-1 prompt bloat (`initial_scene_probe` + 8 passages + 8 tool schemas).
3. **`CPT-4b` path to `3–4s` (🎄):** `v2.43` answered 11/12 items on Turn 1 with zero tool calls; disabling `initial_scene_probe`, switching to compact 6-tool prefill-only schema (`disable_unused_indexes=true`), dropping coarse Teacher Scenes (`use_teacher_scenes=false`), capping `num_predict=550`, fixing `_SUMMARY_CUE_RE` (`sum+ar\w*`), tightening Turn-1 prompt & coverage-rewrite skip, and adding passage-strict citation grounding directly target `~0.95+` @ `3–4s` with `>=0.75` citation support.
