# Phase 5 & Phase 6 — Teacher-Generated RAG Wiring & Speed/Score Evaluation

**Last updated:** 2026-12-26 11:38 UTC  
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

### Wave 4 — Speed-Tuned Drafts (`v2.46`–`v2.49`, `probe=off`, `teacher_compact_grounding=true`)

| Variant | Model | Indexes / Mode | Status | Questions | Correctness | Citation (`v1`) | Latency | QA.csv (4) | Add. Q (2) | set3 (2) | right-set-3 (4) |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v2.46` Speed 3-idx | `qwen3-4b:cpt-dpo` | 3-Idx + Legacy scenes (`probe=off`) | Done | 12 | `0.7812` | `0.3333` | `5.14s` | `0.725` | `0.500` | `0.988` | `0.875` |
| `v2.49` Speed All-4 | `qwen3-4b:cpt-dpo` | All-4 (`probe=off`) | Done | 12 | `0.8458` | `0.3333` | `3.72s` | `0.925` | `0.500` | `0.975` | `0.875` |
| **🎄 `v2.48` Speed 3-idx** | `qwen3:1.7b` | 3-Idx + Legacy scenes (`probe=off`) | **🎄🟢 Done** | 12 | **`0.9042`** | `0.3333` | **`3.87s`** | **`1.000`** | **`1.000`** | `0.975` | `0.725` |
| `v2.47` Speed 3-idx | `qwen4:35b-a3b` | 3-Idx + Legacy scenes (`probe=off`) | Done | 12 | **`0.9833`** | `0.5000` | `11.03s` | `0.975` | `1.000` | `1.000` | `0.975` |

### Wave 4b — Probe-ON Speed-Tuned Drafts (`v2.50`–`v2.52`, `probe=on`, full `8×340` prefill)

| Variant | Model | Indexes / Mode | Status | Questions | Correctness | Citation (`v1`) | Latency | QA.csv (4) | Add. Q (2) | set3 (2) | right-set-3 (4) |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **🟢 `v2.50` Probe-ON 3-idx** | `qwen3-4b:cpt-dpo` | 3-Idx + Legacy scenes (`probe=on`) | **🟢 Done** | 12 | **`0.9781`** | `0.3750` | **`6.53s`** | **`0.975`** | **`1.000`** | **`0.969`** | **`0.975`** |
| `v2.52` Probe-ON 3-idx | `qwen3:1.7b` | 3-Idx + Legacy scenes (`probe=on`) | Done | 12 | `0.7917` | `0.5000` | `4.31s` | `0.662` | `0.950` | `0.975` | `0.750` |
| `v2.51` Probe-ON 3-idx | `qwen4:35b-a3b` | 3-Idx + Legacy scenes (`probe=on`) | Done | 12 | **`0.9507`** | `0.6667` | `13.03s` | `0.981` | `0.750` | `1.000` | `0.996` |

### Full-90 Selection Gate (Complete)

### Full-90 Results (Complete — All 7 Full-90 Runs)

All 7 Full-90 benchmarks completed across all 4 datasets (`90` questions total: `36 + 11 + 15 + 28`, 1 excluded warm-up each, strictly sequential):

| Pipeline | Model | Status | Questions | Correctness | Citation | Latency | vs v2.34 | Notes |
|----------|-------|--------|-----------|-------------|----------|---------|----------|-------|
| `v2.51` | `qwen4:35b-a3b` | 🏆 Audited Winner | `90` (4 datasets) | **`0.9570`** (aud `0.9037`) | **`0.7667`** (aud `0.872–0.933`) | `10.97s` | **+0.0565 corr, -2.31s** | **TOP WINNER** (Step 7 deep audited): beats `v2.34` on all 3 axes; QA `0.9690@8.62s`, Add.Q `0.9273`, set3 `0.9789`, right-set-3 `0.9415`; `$0.00/Q` |
| `v2.54` | `qwen4:35b-a3b` | Done | `90` (4 datasets) | `0.9304` | `0.7556` | `12.29s` | +0.0299 corr, -0.99s | Wave 5 winner; strictly dominated by `v2.51` on all 3 metrics |
| `v2.47` | `qwen4:35b-a3b` | 🟢 Done | `90` (4 datasets) | `0.9252` (aud `0.7994`) | `0.7056` (aud `0.800–0.939`) | **`9.44s`** | +0.0247 corr, -3.84s | Only local pipeline `<10s` with `>0.90` raw corr (`probe=off`) |
| `v2.51` + Luna | `gpt-6-luna` (`none`) | Audited (`$0.043`) | `90` (4 datasets) | `0.8547` (aud `0.8234`) | `0.6222` (aud `0.817–0.978`) | **`4.03s`** | -0.0458 corr, **-9.24s** | **2.7× faster than 35B**, `$0.00047/Q`, only `3/90` hallucinations (beats `v2.47` audited corr by `+2.4 pp`) |
| `v2.48` | `qwen3:1.7b` | Done | `90` (4 datasets) | `0.7818` (aud `0.5741`) | `0.4556` (aud `0.456–0.744`) | **`2.92s`** | -0.1187 corr, -10.36s | Fastest local but collapses to `0.574` audited |
| `v2.50` | `qwen3-4b:cpt-dpo` | Done | `90` (4 datasets) | `0.7705` (aud `0.6857`) | `0.5889` (aud `0.644–0.811`) | `5.08s` | -0.1300 corr, -8.20s | CPT-4b Full-90 collapse vs subset12 (`0.9781`) |
| `v2.43` | `qwen3-4b:cpt-dpo` | Done | `90` (4 datasets) | `0.7619` (aud `0.7142`) | `0.6222` (aud `0.678–0.794`) | `5.31s` | -0.1386 corr, -7.97s | Best small model under audit (`0.7142`) |
| `v2.34` (baseline) | `qwen4:35b-a3b` | Released | `90` (4 datasets) | `0.9005` | `0.7556` | `13.28s` | — | Released default control (untouched) |

### Step 7 Multi-Subagent Deep Audits (Complete)
- **`v2.51` Local `qwen4:35b-a3b` (Primary Winner):** [`v2.51-step7-deep-audit.md`](v2.51-step7-deep-audit.md) | [`v2.51-four-dataset-index-metrics.md`](v2.51-four-dataset-index-metrics.md) | [`v2.51-qm-metrics.md`](v2.51-qm-metrics.md)
- **`v2.51` OpenAI `gpt-6-luna` (`reasoning_effort="none"`, `$0.0427` total, `$0` audit spend):** [`v2.51-gpt-6-luna-step7-deep-audit.md`](v2.51-gpt-6-luna-step7-deep-audit.md) | [`v2.51-gpt-6-luna-four-dataset-index-metrics.md`](v2.51-gpt-6-luna-four-dataset-index-metrics.md) | [`v2.51-gpt-6-luna-qm-metrics.md`](v2.51-gpt-6-luna-qm-metrics.md) (`0.8234` audited corr, `0.9778` corpus-grounded cit with only `3/90` hallucinations, `4.03s` mean, `0.9608` faith / `0.9284` rel)
- **Fresh-Context Mistral 3-Pillar Audits (Correctness + Citation + Latency) on Other Full-90 Candidates:** [`v2.47`](v2.47-audited-correctness.md) (`0.7994` audited corr / `0.8000–0.9389` cit / `9.44s` PASS), [`v2.43`](v2.43-audited-correctness.md) (`0.7142` / `0.6778–0.7944` / `5.31s` PASS), [`v2.50`](v2.50-audited-correctness.md) (`0.6857` / `0.6444–0.8111` / `5.08s` PASS, 1 mid-run `1531 ms` reload), [`v2.48`](v2.48-audited-correctness.md) (`0.5741` / `0.4556–0.7444` / `2.92s` PASS).

**Key findings:**
1. **`v2.51` is the Full-90 winner** — beats `v2.34` on all metrics, first pipeline above `0.75` citation target
2. **CPT-4b overfitting confirmed** — `v2.50` (`0.9781` subset12) and `v2.43` (`0.9385` subset12) both collapse to `~0.76-0.77` on Full-90
3. **35B is the only viable path** — smaller models cannot handle Full-90 complexity even with teacher indexes
4. **Wave 5 drafts (`v2.53`, `v2.54`)** target the remaining gaps: micro-detail tool escalation, out-of-corpus abstention, passage-literal citations

### Key Stage A + Wave 1 + Wave 4 Evidence Driving Wave 4b (`v2.50`–`v2.52`)

1. **First 🎄 `3–4s` + `>0.90` draft:** `v2.48` (`qwen3:1.7b`) hit **`0.9042` @ `3.87s`** (`QA=1.000`, `Add. Q=1.000`, `set3=0.975`), and `v2.47` (`qwen4:35b-a3b`) cut latency by `-5.5s` (`16.52s -> 11.03s`) while holding **`0.9833`**.
2. **`sum+ar\w*` fix verified:** Item `87382e52` ("sumary of first book") jumped from `0.50` (`v2.43`) to **`1.00`** across `v2.46`, `v2.49`, and `v2.47`.
3. **Why `probe=off` + `teacher_compact_grounding=true` hurt citations (`0.33–0.50`) and `CPT-4b` (`0.78–0.85`):** Dropping `initial_scene_probe` lost fine-grained scene details (`74355fed`, `2e5eecdb`, digging-pipe warm-up), while trimming `shown_passages` from `8×340` to `6×280` chars removed the literal source sentences needed for `citation_support_v1`.
4. **Wave 4b (`v2.50`–`v2.52`, next):** Keep `initial_scene_probe=true`, Legacy scenes (`use_teacher_scenes=false`), full `8×340` prefill passages (`teacher_compact_grounding=false`), and `sum+ar\w*`, while keeping only the pure-speed wins (`disable_unused_indexes=true`, `max_turns=3`, `num_predict=600/700/500`).

## Wave 5c — Mixed12 Concise 35B Screen

| Pipeline | Correctness | Citation | Latency | Gate result |
| --- | ---: | ---: | ---: | --- |
| `v2.51` | `0.9076` | `0.7083` | `9.82s` | Full-90 score baseline; mixed12 diagnostic |
| `v2.54` | `0.9090` | `0.7500` | `10.38s` | Citation improved; latency/score miss |
| `v2.56` | `0.8604` | `0.7083` | `9.66s` | Speed met; correctness/citation miss |
| `v2.57` | `0.6965` | `0.8333` | `7.14s` | Fastest; correctness rejection |

Both new drafts ran sequentially on the same 12 mixed12 IDs with `--confirm-eval`. No Full-90 run was performed. A repeated v2.54 control varied (`0.8792` correctness / `0.8333` citation / `11.63s`), so mixed12 results are diagnostic rather than promotion evidence.
