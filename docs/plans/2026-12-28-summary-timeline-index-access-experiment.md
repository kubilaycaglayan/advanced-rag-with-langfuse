# Controlled Experiment Plan: Summary & Timeline Index Access (`v2.59`–`v2.63`)

## Goal

Give the agent reliable, corpus-agnostic access to both **Teacher Hierarchical Summaries** (`hierarchy.json`) and **Teacher Extracted Timeline Events** (`timeline-events.json`)—both in Turn-1 prefill and via dedicated agent tools—while isolating the correctness and latency impact of each change against the released default baseline **`v2.51`** (`qwen4:35b-a3b`).

All changes follow [`EXPERIMENTING.md`](../../EXPERIMENTING.md) and [`AGENTS.md`](../../AGENTS.md): strictly corpus-agnostic, question-agnostic, opt-in via boolean flags so `v2.51` stays immutable, and logged to Langfuse.

## Architecture & Feature Flags

Each opportunity is gated by one independent boolean flag registered in `app/settings_definitions.py`, `app/pipelines/catalog.py`, and `app/pipelines/resolver.py`, and mapped to its own `status: "draft"` pipeline in `pipelines.md`:

| Step | Draft Pipeline | Opt-in Flag | Isolated Change | Primary Target | Main Risk to Watch |
|---|---|---|---|---|---|
| 0 (Baseline) | `v2.51` (released) | *(none)* | Current production default (`qwen4:35b-a3b`) | Control baseline | — |
| 1 | `v2.59` (draft) | `teacher_hierarchy_broad_prefill` | In `teacher_hierarchy_prefill_bundle`: fallback to `corpus_main_plotline` + compact `documents[*].summary` (with grounded passages) on overview/stopword-only/weak-retrieval queries + cached semantic matching over hierarchy nodes | Broad & ambiguous queries (e.g., `"What is this about?"`) | Extra prefill tokens on queries that accidentally trigger fallback |
| 2 | `v2.60` (draft) | `teacher_hierarchy_tool` | Add corpus-agnostic `get_summary` tool (`scope`: corpus/document/subplots/reversals/chapters, `query`) + 1-line prompt hint scoped to broad/ambiguous overview questions | Turn-1+ summary recovery when prefill misses | Tool over-calling on narrow factual questions (+1 turn) & static prefix token cost |
| 3 | `v2.61` (draft) | `teacher_events_broad_prefill` | In `teacher_events_prefill_bundle`: cached semantic matching over `timeline-events.json` (reusing query embedding) + broad-chronology milestone fallback + log empty `q_words` lookups | Paraphrased / broad chronology queries | Irrelevant timeline leads injected into non-temporal queries |
| 4 | `v2.62` (draft) | `teacher_events_tool` | Add corpus-agnostic `search_timeline` tool (`query`, `people`, `limit`) + 1-line prompt hint scoped to order/before-after/chronology questions | Turn-1+ event-order & character-arc lookup | Tool over-calling on non-temporal factual questions (+1 turn) |
| 5 | `v2.63` (draft) | *(winning flags only)* | Combine only the flags that passed isolated gating in Steps 1–4 | Full combined effect | Interaction effects (dual tool schemas or duplicate prefill leads) |

## Locked `v2.51` Baselines (No Redundant Baseline Run Needed)

Fresh non-derived `v2.51` (`qwen4:35b-a3b`) runs already exist in Langfuse and `data/millennium/experiments.sqlite3` (2026-12-28):

| Dataset | Baseline Execution ID | Items | Mean `answer_correctness_v2` |
|---|---|---|---|
| `QA.csv` | `d316811d-2cde-4e11-8301-a2730e544a2f` | 36 | `0.9530` |
| `Additional Questions` | `e079c396-448f-4766-a4c7-e4ce48ea281e` | 11 | `0.9364` |
| `set3` | `f42ea54e-7686-45e4-a7a8-d31bb5a46d41` | 15 | `0.8156` |
| `right-set-3` | `688aa5b8-065c-4638-b0d9-caf49aff3974` | 28 | `0.9314` |

## Selected Gate A / Gate B Questions (Data-Backed)

Every control question is a multi-turn or low-scoring `v2.51` item so regressions, speedups, and tool over-calling are clearly exposed:

| Role | Dataset / Source | Item / Trace ID | Question | `v2.51` Baseline (Score / Latency / Tools) |
|---|---|---|---|---|
| Overview target 1 (Gate A for Steps 1–2) | Interactive | `ed4dd46ca382...` | `What is this about?` | incomplete / `19.83s` / 3 turns, 0 tools (2 nudges) |
| Overview target 2 | `right-set-3` | `87382e52-ad6...` | `what is the sumary of the first book?` | `1.000` / `20.38s` / 4 tools |
| Chronology target 1 (Gate A for Steps 3–4) | `Additional Questions` | `2dc486ee-9bb...` | `How did Mikael found who was in the photo that Harriet was afraid of? Who helped him, and how did he trace? ...` | `0.800` / `18.74s` / 5 tools |
| Chronology target 2 | `QA.csv` | `2b47ac9a-3e5...` | `How does Lisbeth Salander acquire her massive personal fortune?` | `0.525` / `16.71s` / 4 tools |
| Narrow control 1 (Gate A narrow control) | `right-set-3` | `b2919027-a60...` | `What Paolo Roberto was thinking when he was in a fight with Niederman?` | `0.500` / `15.49s` / 6 tools |
| Narrow control 2 | `QA.csv` | `f59e5c80-b58...` | `Who tried to shoot Mikael?` | `0.500` / `14.10s` / 4 tools |

## Execution Protocol (Speed & Correctness Gates)

Run every step sequentially—do not start Step `N+1` until Step `N` is measured and logged in `docs/experiments/`. Repeat noisy items 2–3 times to eliminate random variation before making a keep/drop decision.

| Gate | Scope | Warm-up & Execution | Pass Criteria (Speed & Correctness) |
|---|---|---|---|
| **Gate A: Single-question isolation** | 1 target question + Narrow control 1 (`b2919027-a60`) | Warm up Ollama (`qwen4:35b-a3b`) + retrieval models; run draft via one-off app container (repeat 2–3x if noisy) and compare against existing `v2.51` Langfuse baseline | Target faster and/or higher correctness; narrow control has no correctness drop, no latency spike, and no unintended new-tool call |
| **Gate B: Controlled 6-question slice** | All 6 locked questions above | Same warm-up; repeat 2–3x if variance appears; compare against existing `v2.51` baselines | Correctness ≥ baseline; speed improved on targets with no latency regression on narrow controls |
| **Gate C: All-datasets validation (winners only)** | All 4 Millennium datasets (`QA.csv`, `Additional Questions`, `set3`, `right-set-3` = 90 items) on `v2.63` combination | Warm-up + full 4-dataset run logged to Langfuse against existing `v2.51` baselines | Overall correctness ≥ `v2.51` and latency improved or neutral across all 4 datasets |

## Metrics Tracked (Langfuse + `docs/experiments/`)

| Metric | Why It Matters |
|---|---|
| Correctness / Judge score | Hard gate—must not regress on narrow or full-dataset questions |
| Total latency & TTFT (mean, median, p95) | Verifies KV-cached schema cost and turn-reduction savings |
| Turns & tool calls per question | Directly measures turn savings on broad/chronology queries and detects tool over-calling on narrow controls |
| New-tool precision (calls on target vs control questions) | Quantifies whether the 1-line prompt hint keeps `get_summary` / `search_timeline` tightly scoped |
| `teacher_hierarchy_lookup` / `teacher_events_lookup` hit rate | Confirms prefill fallback actually fires when needed and stays quiet otherwise |

## Step-by-Step Implementation Order

0. **Out-of-dataset baseline (`v2.51` ×2)**: Before Step 1, warm up `v2.51` (`qwen4:35b-a3b`) and run any out-of-dataset question (`"What is this about?"`) 2× (cache bypassed) to establish a clean warmed-up baseline alongside the existing 4-dataset `v2.51` Langfuse runs.
1. **Step 1 (`v2.59`)**: Implement `teacher_hierarchy_broad_prefill`, add unit tests, run Gate A -> Gate B (repeating 2–3x if noisy) vs existing `v2.51` Langfuse baselines, record findings.
2. **Step 2 (`v2.60`)**: Implement `teacher_hierarchy_tool` (`get_summary` + mild prompt line), add unit tests, run Gate A -> Gate B vs `v2.51`, record findings.
3. **Step 3 (`v2.61`)**: Implement `teacher_events_broad_prefill`, add unit tests, run Gate A -> Gate B vs `v2.51`, record findings.
4. **Step 4 (`v2.62`)**: Implement `teacher_events_tool` (`search_timeline` + mild prompt line), add unit tests, run Gate A -> Gate B vs `v2.51`, record findings.
5. **Step 5 (`v2.63`)**: Combine passing flags into `v2.63`, run Gate B -> Gate C across all 4 datasets (`QA.csv`, `Additional Questions`, `set3`, `right-set-3`), and summarize go/no-go.

## Completion & Hygiene

- Leave the released default pipeline (`v2.51` and `pipelines.sha256`) completely unchanged.
- Document every step's baseline comparisons, Langfuse trace/run IDs, speed/correctness gates, and final summary in `docs/experiments/`.
- Keep only clean, tested draft pipelines, code, tests, and docs; remove any temporary scratch artifacts and commit all changes so the working tree is clean.
