# Teacher-Generated Global Indexes — Plan & Progress Timeline

**Updated:** 2026-12-25 20:15 UTC  
**Baseline pipeline:** `v2.34` (released default, untouched)  
**Target:** High-accuracy, quote-grounded, entailment-verified global indexes built offline by `qwen4:35b-a3b` for small-model RAG (`qwen3:4b-instruct-2507-q4_K_M`, `qwen3:8b` fallback).

## General Plan Layout

```mermaid
flowchart TD
    subgraph sig["Experiment Roadmap — v2.34 baseline -> Teacher-Generated Global Indexes"]
        direction TB

        subgraph done_base["1. Baselines & Tooling"]
            S0["[DONE] Stage 0: Full-Context Teacher Upper Bound\nqwen4:35b-a3b think=low, temp=1 -> 0.9900 (90/90) | Visualizer: none"]
            S1["[DONE] Stage 1: Student 4b Baseline + Failure Audit\nv2.34 + qwen3:4b -> 0.5883 at 3.46s | Visualizer: Legacy tab only (untouched)"]
            VIS["[DONE] Parallel Track: Index Visualizer Tabs\nAdded Teacher-Generated tab on :8765 alongside Legacy tab"]
            S2["[DONE] Stage 2: Pilot Harness & Multi-Core Grounder\nPass 1/2/3 pipeline + 4s grounder | Visualizer: none (staging)"]
        end

        subgraph v1_track["2. First Generation Pass (748k think=off -> Superseded)"]
            S3A["[ISSUES] Stage 3a v1: Entity cards (v1)\n0.8839 match; cross-book conflations | Visualizer: Teacher -> Entity cards (v1 live)"]
            S3B["[DONE - DIAGNOSTIC] Stage 3b: 10-Item 4b Sanity Check\nv2.34 skips entity-claims-v2 prefill | Visualizer: none"]
            S4A["[ISSUES] Stage 4a v1: Extracted Events (v1)\n0.923 match, false facts | Visualizer: Teacher -> Extracted Events (superseded)"]
            S4B["[STOPPED] Stage 4b v1: Hierarchical Summaries\nHalted early | Visualizer: none"]
        end

        subgraph reset_now["3. Index-Quality Reset — Pilot Passed"]
            P1["[DONE] Phase 1: Single-Doc Pilot (Doc 2)\nExtracted Events 94.3%, Hierarchical Summaries 98.35% | Visualizer: none (pilot)"]
            P2["[DONE] Phase 2: Independent Pilot Audit\n~2x speed, 28.65 GiB GTT, 0 bleed | Visualizer: none (pilot)"]
        end

        subgraph index_scale["4. Full Clean Index Build & Dual-Model Fact-Audit Gate — DONE"]
            P3["[DONE] Phase 3: Extracted Events & Hierarchical Summaries (All 3 Docs)\n117 events + 95 chapters / 358 scenes / corpus arcs generated & grounded"]
            P4["[DONE] Phase 4: Clean Entity cards Rebuild\nDoc 1 63, Doc 2 65, Doc 3 62 -> fixed false merges (155 distinct entities, 91.03% quote match)"]
            P45["[DONE] Phase 4.5: Dual-Model Full-Book Audit, Surgical Repair & Publish\n528 audited fixes (273 local qwen4 + 255 audited OpenAI Luna @ $1.13); published live to :8765"]
        end

        subgraph rag_later["5. RAG Pipeline Wiring & Evaluation — Next"]
            P5["[NEXT] Phase 5: Opt-in RAG Pipeline Wiring\nWire Teacher Entity cards, Extracted Events, Hierarchical Summaries, Scene Summary Embeddings (keep Legacy & v2.34 intact)"]
            P6["[LATER] Phase 6: 90-Item Langfuse A/B Evaluations\nMeasure qwen3:4b (and 8b fallback) lift | Visualizer: none"]
            P7["[LATER - OPTIONAL] Phase 7: Targeted Student Tuning\nFocused SFT/DPO if needed | Visualizer: Legacy -> Model Chat (optional)"]
        end

        S0 --> S1
        S1 --> S2
        S1 --> VIS
        S2 --> S3A
        S3A --> S3B
        S3A --> S4A
        S4A --> S4B
        S3A -. "root cause: 748k think=off bleed" .-> P1
        S4A -. "root cause: quote-match != truth" .-> P1
        S4B -. "reset before scaling" .-> P1
        P1 --> P2
        P2 --> P3
        P3 --> P4
        P4 --> P45
        P45 --> P5
        S3B -. "pipeline fix deferred" .-> P5
        P5 --> P6
        P6 --> P7
    end

    classDef done fill:#d4edda,stroke:#28a745,color:#155724,stroke-width:2px
    classDef issue fill:#fff3cd,stroke:#d39e00,color:#856404,stroke-width:2px
    classDef stopped fill:#f8d7da,stroke:#dc3545,color:#721c24,stroke-width:2px
    classDef active fill:#cce5ff,stroke:#004085,color:#004085,stroke-width:3px
    classDef next fill:#e2d9f3,stroke:#6f42c1,color:#3d1a78,stroke-width:2px
    classDef later fill:#e9ecef,stroke:#6c757d,color:#383d41,stroke-width:1px

    class S0,S1,VIS,S2,S3B,P1,P2,P3,P4,P45 done
    class S3A,S4A issue
    class S4B stopped
    class P5 next
    class P6,P7 later
```

## Status Legend & Step Breakdown

| Status | Step | Visualizer Index Touchpoint (`:8765`) | What Happened / What Comes Next |
|---|---|---|---|
| **DONE** | **Stage 0 & Stage 1** | None (`Legacy` tab stays untouched baseline) | Verified teacher upper bound (`0.9900`, `34.11 s`) and student `qwen3:4b` `v2.34` baseline (`0.5883`, `3.46 s`), plus 43-item failure audit (`stage1-audit/4b-baseline-failure-audit.md`) and initial KV freeze (`stage1-kv-freeze.md`). |
| **DONE** | **Visualizer Tabs & Stage 2 Harness** | Added `Teacher-Generated` tab (`?version=teacher`) wiring `Entity cards`, `Extracted Events`, `Hierarchical Summaries`, and `Scene Summary Embeddings` alongside `Legacy` | Added read-only `Legacy` / `Teacher-Generated` version tabs on `:8765` (`frontends/index-visualization/server.py`), resumable extraction ledgers, and 4-second multi-core quote grounding (`5f41b54`). |
| **ISSUES** | **Stage 3a v1 & Stage 4a v1** | `Teacher-Generated` -> `Entity cards` (`/entity-cards?version=teacher`, v1 still live pending Phase 4.5 replacement) & `Extracted Events` (v1 already superseded by Phase 3) | Built v1 `Entity cards` (`ec2_a7a2849d...`, `0.8839`) and v1 `Extracted Events` (`0.923`), but audit uncovered severe factual errors (cross-book entity conflations, false deaths, reversed actions, missed core plots) caused by `enable_thinking=false` + `temp=0` + `repeat_penalty=1.05` over 748k tokens. |
| **DONE (DIAGNOSTIC)** | **Stage 3b 10-Item Sanity Check** | None (reads `Entity cards` offline only) | Confirmed `v2.34` sets `disable_unused_indexes: true` and skips `entity-claims-v2` in Turn-1 prefill; pipeline wiring is intentionally deferred until the indexes themselves are clean. |
| **STOPPED** | **Stage 4b v1 Summaries** | None (halted before writing `Hierarchical Summaries` or `Scene Summary Embeddings`) | Aborted early so we do not generate another index on the broken `748k think=off` setup. |
| **DONE** | **Phase 1 & 2: Doc 2 Pilot + Audit** | None (pilot outputs staged under `pilot-perdoc-low/`) | Validated per-document `~242k` KV + `think="low"` + `temp=1.0` + `rep=1.0`: `Extracted Events` **33/35 (94.3%)**, `Hierarchical Summaries` **179/182 (98.35%, 131 scenes, 7/8 Attempt 1, 0 repairs)**, **36–43 tok/s**, **28.65 GiB GTT**, 0 cross-book bleed. |
| **DONE** | **Phase 3: Extracted Events & Hierarchical Summaries** | `Teacher-Generated` -> `Extracted Events` (`/extracted-events?version=teacher`) & `Hierarchical Summaries` (`/hierarchical-summaries?version=teacher`); staged `scenes.jsonl` for `Scene Summary Embeddings` | Built per-document with high quote match (`117/118 = 99.15%` events, `526/538 = 97.77%` summaries, 95 chapters, 358 scenes, corpus arcs); initial macro/scene factual issues fully audited and repaired in Phase 4.5. |
| **DONE** | **Phase 4: Clean Entity cards** | Replaces v1 on `Teacher-Generated` -> `Entity cards` (`/entity-cards?version=teacher`) | Rebuilt per-document (`Doc 1: 63`, `Doc 2: 65`, `Doc 3: 62`, 0 cross-book bleed), fixed cross-document merge collapse (`1752776`, restoring `155` distinct entities including `Harriet Vanger`, `Anita Vanger`, `Holger Palmgren`, `Miriam Wu`, `Mia Johansson`) and Pass-3 orphan alias-evidence bug (`888104a`), grounding cleanly at **`4,923 / 5,408 = 91.03%`** (`ec2_0b9d2d5d...`, `0` self-loops, `0` CJK/mojibake). |
| **DONE** | **Phase 4.5: Dual-Model Full-Book Audit, Surgical Repair & Publish** | Republished clean audited `Teacher-Generated` -> `Entity cards` (`ec2_0b9d2d5d...`), `Extracted Events` (`117` events), and `Hierarchical Summaries` (`95` chapters, `358` scenes, corpus arcs) on `:8765`; `Legacy` tab untouched | Completed single bounded local `qwen4:35b-a3b` full-book warm-KV pass (`273` verified fixes across all 3 books) + cost-capped OpenAI `gpt-5.6-luna` full-book & corpus-arc cross-check (**`$1.13` total project spend**, `255` human-audited fixes + rescued catches = **`528` total verified fixes**). Eliminated all 22 known error patterns (`0/0/0`), all self-loops (`0`), and bogus aliases; verified HTTP 200 live on `:8765`. |
| **NEXT** | **Phase 5–7: RAG Wiring, Langfuse Eval & Optional Tuning** | Reads audited `Teacher-Generated` indexes (`Entity cards`, `Extracted Events`, `Hierarchical Summaries`, `Scene Summary Embeddings`) in opt-in RAG pipeline; Phase 7 optionally adds tuned model to `Legacy` -> `Model Chat` (`/model-chat`) | Wire verified teacher indexes into an opt-in RAG pipeline (leaving `v2.34` and `Legacy` indexes untouched), run 90-item `qwen3:4b` / `qwen3:8b` Langfuse A/B evals one index at a time, and run targeted student tuning only if gaps remain. |

## Index Visualizer Naming Reference (`http://127.0.0.1:8765`)

| Visualizer Index Label | Version Tab & Route | `server.py` Flag / Source | Experiment Touchpoints & Current State |
|---|---|---|---|
| **Entity cards** | `Legacy`: `/entity-cards`<br>`Teacher-Generated`: `/entity-cards?version=teacher` | `--teacher-entity-index` (`ec2_0b9d2d5d...`) | **Phase 4 & 4.5 DONE (Live)**: `155` audited canonical cards, `91.03%` quote match, `0` self-loops; ready for **Phase 5** RAG prefill |
| **Extracted Events** | `Legacy`: `/extracted-events`<br>`Teacher-Generated`: `/extracted-events?version=teacher` | `--teacher-events` (`timeline-events.json`) | **Phase 3 & 4.5 DONE (Live)**: `117` audited major plot events; ready for **Phase 5** RAG wiring |
| **Hierarchical Summaries** | `Teacher-Generated` only: `/hierarchical-summaries?version=teacher` | `--teacher-hierarchy` (`hierarchy.json`) | **Phase 3 & 4.5 DONE (Live)**: audited corpus arcs, 3 doc summaries/plotlines/subplots/reversals, 95 chapters, 358 scenes; ready for **Phase 5** RAG wiring |
| **Scene Summary Embeddings** | `Legacy`: `/scene-summary-embeddings`<br>`Teacher-Generated`: `/scene-summary-embeddings?version=teacher` | `--teacher-scenes` (versioned Qdrant `teacher_scenes_*` from `scenes.jsonl`) | Clean `358`-scene `scenes.jsonl` staged in `data/millennium/teacher-indexes/scenes.jsonl`; optional embed & wire in **Phase 5** |
| **Passage Embeddings** | `Legacy` only: `/passage-embeddings` | Existing Qdrant passage collection | **Untouched** (read-only grounding source via `passages-v2.34.json`) |
| **Keyword & Name Lookup** | `Legacy` only: `/keyword-name-lookup` | Existing lexical/name lookup | **Untouched** |
| **Contextual Passage Embeddings** | `Legacy` only: `/contextual-passage-embeddings` | Existing contextual embeddings | **Untouched** |
| **Model Chat** | `Legacy` only: `/model-chat` | `--chat-model` | **Untouched** (optional **Phase 7** tuned student chat target) |
