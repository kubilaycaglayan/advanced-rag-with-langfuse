# Teacher-Generated Global Indexes — Plan & Progress Timeline

**Updated:** 2026-12-26 11:38 UTC  
**Baseline pipeline:** `v2.34` (released default, untouched — `0.9005` @ `13.28s` on `qwen4:35b-a3b`; `0.5883` @ `3.46s` on `qwen3:4b`)  
**Target:** High-accuracy, quote-grounded, entailment-verified global indexes built offline by `qwen4:35b-a3b` wired into corpus-agnostic draft pipelines (`v2.35+`) that protect `>0.90` correctness while beating archive speeds (`<10s`, stretch `3–4s`, `$0` further OpenAI spend).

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

        subgraph rag_later["5. RAG Pipeline Wiring, Benchmarks & Audit — DONE (AWAITING PROMOTION APPROVAL)"]
            P46["[DONE] Phase 4.6: Teacher Scene Summary Embeddings\n358 audited scenes embedded into Qdrant teacher_scenes_*; all 4/4 Teacher links live on :8765"]
            P5["[DONE] Phase 5: Corpus-Agnostic Draft Pipelines (v2.35-v2.45)\nManifest auto-resolution + Entity cards OPEN + 11 draft versions committed (v2.34 default untouched)"]
            P6["[DONE] Phase 6: Staged Benchmarks (12 Hard -> Wave 5 -> 6 Full-90 Runs)\nv2.51 wins Full-90 (0.9570 corr, 0.7667 cit, 10.97s); v2.47 green runner-up (0.9252 @ 9.44s)"]
            P65["[DONE] Phase 6.5: 5-Pillar Multi-Subagent Deep Audit (v2.51 Only)\nJudge/timing/4-table index/qm_*/integrity audits complete ($0 OpenAI) -> awaiting user promotion pick"]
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
        P45 --> P46
        P46 --> P5
        S3B -. "pipeline fix applied" .-> P5
        P5 --> P6
        P6 --> P65
    end

    classDef done fill:#d4edda,stroke:#28a745,color:#155724,stroke-width:2px
    classDef issue fill:#fff3cd,stroke:#d39e00,color:#856404,stroke-width:2px
    classDef stopped fill:#f8d7da,stroke:#dc3545,color:#721c24,stroke-width:2px
    classDef active fill:#cce5ff,stroke:#004085,color:#004085,stroke-width:3px
    classDef next fill:#e2d9f3,stroke:#6f42c1,color:#3d1a78,stroke-width:2px
    classDef later fill:#e9ecef,stroke:#6c757d,color:#383d41,stroke-width:1px

    class S0,S1,VIS,S2,S3B,P1,P2,P3,P4,P45,P46,P5,P6,P65 done
    class S3A,S4A issue
    class S4B stopped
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
| **DONE** | **Phase 4.6 & Phase 5: Scene Embeddings & Draft Pipeline Wiring** | All **4/4** `Teacher-Generated` indexes live on `:8765` (`Entity cards`, `Scene Summary Embeddings`, `Extracted Events`, `Hierarchical Summaries`); `Legacy` untouched | Embedded all `358` audited scenes into Qdrant (`teacher_scenes_5359480156b5`), added corpus-local Teacher manifest auto-resolution (`use_teacher_*`), opened Entity cards tools + compact formatter, and committed 11 draft pipelines (`v2.35`–`v2.45`, `156/156` tests green, `v2.34` default untouched). |
| **DONE** | **Phase 6: Pipeline Variations & Speed/Score Benchmarks** | Reads all 4 audited `Teacher-Generated` indexes (`v2.35`–`v2.58` drafts); `v2.34` and `Legacy` remain untouched | Completed Stage A, Wave 1, Wave 4/4b, Wave 5a/5b/5c (`mixed12`), and 6 Full-90 Langfuse runs (`v2.51`, `v2.54`, `v2.47`, `v2.48`, `v2.50`, `v2.43`) at `$0` OpenAI spend. **`v2.51`** won Full-90 (`0.9570` corr / `0.7667` cit / `10.97s`), with `v2.47` (`0.9252 @ 9.44s`) as `<10s` 🟢 speed runner-up. |
| **DONE** | **Phase 6.5: Multi-Subagent Deep Audit (v2.51 Only) & Promotion** | Audited `v2.51` across all 6 observed index families (`Teacher Entity cards`, `Teacher Extracted Events`, `Teacher Hierarchical Summaries`, `Legacy Scene Summary Embeddings`, `Legacy passages`, `Legacy name/stats`); `v2.34` remains untouched until user approval | Completed all 5 audit pillars (`phase5-6-eval/v2.51-step7-deep-audit.md`, `v2.51-four-dataset-index-metrics.md`, `v2.51-qm-metrics.md`): Timing 100% PASS, Integrity 5/5 PASS (`$0.00` OpenAI across 193 runs), Index observability 90/90 `0` errors (`1,475` logical accesses, `350` Qdrant calls, `26` new cited passages from Teacher Entity cards), `qm_faithfulness=0.9963` / `qm_relevancy=0.9667` (retrieval qrels v5 mismatch flagged), and `qwen3:8b` judge bias honestly reported (`~90.0%` audited accuracy / `87.2%–93.3%` audited citation integrity). Ready for user promotion sign-off. |

## Phase 6 Pipeline Variations Outline (`v2.35`–`v2.52`, `v2.34` Default Untouched)

Target bar from `docs/archive/best-performing-versions.md` & `v2.34` validation: protect **`>0.90` correctness** (and `>=0.75` citation support) while beating archive speeds (**`<10s`**, stretch **`3–4s`**) with **`$0` extra OpenAI spend** (`🟢` marks runs with latency `<10s` and correctness `>0.90`). **Full-90 selection gate:** run all `🟢` drafts on the full 90-question set across all 4 datasets (and if fewer than 3 drafts are `🟢`, run the top 3 winners overall). Every run records full Lead-3 index/tool observability (call timing, stage, tool position, usefulness per index, and Qdrant calls); full 90-question winners also get a 4-table index-observability report matching `v2.29`. Execution follows `EXPERIMENTING.md` (warm-up -> 12-item diagnostic slice across all 4 datasets -> full 90-question Langfuse runs across `QA.csv`, `Additional Questions`, `set3`, `right-set-3`).

| Wave | Draft | Model | Questions | Entity cards | Scene Summary Embeddings | Extracted Events | Hierarchical Summaries | Entity Cards Tools | Status | Correctness | Citation | Latency | Notes / Goal |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Control** | `v2.34` (released) | `qwen4:35b-a3b` | `90` (full) | OFF | Legacy | OFF | OFF | Closed | Done | `0.9005` | `0.7556` | `13.28s` | Full 4-dataset default control |
| **Control** | `v2.34` (released) | `qwen4:35b-a3b` | `12` (slice) | OFF | Legacy | OFF | OFF | Closed | Done | `0.9094` | `0.6250` | `17.26s` | 12-item diagnostic slice control |
| **Control** | `v2.34` + `4b` | `qwen3:4b-instruct-2507-q4_K_M` | `90` (full) | OFF | Legacy | OFF | OFF | Closed | Done | `0.5883` | `0.7167` | `3.46s` | Full 4-dataset Stage 1 4B baseline |
| **Control** | `v2.34` + `4b` | `qwen3:4b-instruct-2507-q4_K_M` | `12` (slice) | OFF | Legacy | OFF | OFF | Closed | Done | `0.0542` | `0.6250` | `4.46s` | 12 hardest Stage 1 failure slice |
| **Wave 1** | `v2.35` | `qwen4:35b-a3b` | `12` (slice) | **Teacher ON** | Legacy | OFF | OFF | **Open** | Done | **`0.9875`** | **`0.6667`** | `16.26s` | `+0.078` lift, `-1.0s` vs control |
| **Wave 1** | `v2.36` | `qwen4:35b-a3b` | `12` (slice) | OFF | **Teacher ON** | OFF | OFF | Closed | Done | `0.8271` | `0.5833` | `16.04s` | `-0.082` vs Legacy scenes alone |
| **Wave 1** | `v2.37` | `qwen4:35b-a3b` | `12` (slice) | OFF | Legacy | **Teacher ON** | OFF | Closed | Done | **`0.9799`** | `0.6250` | `16.28s` | `+0.071` lift, `-1.0s` vs control |
| **Wave 1** | `v2.38` | `qwen4:35b-a3b` | `12` (slice) | OFF | Legacy | OFF | **Teacher ON** | Closed | Done | **`0.9917`** | **`0.7500`** | `16.86s` | Highest single-index score & citation (`+0.082`) |
| **Wave 1** | `v2.35` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | `12` (slice) | **Teacher ON** | Legacy | OFF | OFF | **Open** | Done | `0.7889` | `0.5417` | `6.39s` | Strongest single index on CPT-4b (`set3 0.96`, `rs3 0.97`) |
| **Wave 1** | `v2.36` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | `12` (slice) | OFF | **Teacher ON** | OFF | OFF | Closed | Done | `0.4073` | `0.6250` | `4.36s` | Weakest single index on CPT-4b |
| **Wave 1** | `v2.37` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | `12` (slice) | OFF | Legacy | **Teacher ON** | OFF | Closed | Done | `0.4490` | `0.4167` | `4.88s` | Events alone (`QA 0.63`) |
| **Wave 1** | `v2.38` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | `12` (slice) | OFF | Legacy | OFF | **Teacher ON** | Closed | Done | `0.4420` | `0.4583` | `4.28s` | Hierarchy alone (`QA 0.61`, `Add. Q 0.45`) |
| **Wave 2** | `v2.39` | `qwen4:35b-a3b` | `12` (slice) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Open** | Done | **`0.9903`** | `0.6250` | `16.52s` | Full teacher parity (`5.5–6.6s` 1-turn) |
| **Wave 2** | `v2.40` | `qwen4:35b-a3b` | `12` (slice) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | Prefill-only | Done | **`0.9667`** | **`0.7083`** | `15.68s` | Faster & higher citation than open |
| **Wave 3** | `v2.41` | `qwen3:8b` | `12` (slice) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Open** | Done | `0.7625` | `0.3750` | `10.00s` | Slower per token than 35B MoE & 4B |
| **Wave 3** | `v2.42` | `qwen3:4b-instruct-2507-q4_K_M` | `12` (slice) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Open** | Done | `0.6931` | `0.5417` | `5.97s` | General 4B |
| **Wave 3** | `v2.43` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | `12` (slice) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Open** | 🟢 Done | **`0.9385`** | `0.5833` | **`7.45s`** | 🟢 11/12 `0.90–1.00`, 0 tool calls (`3–4s` base) |
| **Wave 3** | `v2.44` | `qwen3:1.7b` | `12` (slice) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Open** | Done | `0.8396` | `0.5000` | **`4.88s`** | 11/12 avg `3.7s`; 1 hit 1600-tok cap |
| **Wave 3** | `v2.45` | `qwen3-1.7b:cpt-expA-q4km` | `12` (slice) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Open** | Done | `0.6816` | `0.3333` | `3.14s` | Fastest raw speed |
| **Wave 4** | `v2.46` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | `12` (slice) | **Teacher ON** | Legacy | **Teacher ON** | **Teacher ON** | Prefill-only | Done | `0.7812` | `0.3333` | `5.14s` | `probe=off` + 6×280 cap hurt recall & citations (`87382e52` -> `1.00`) |
| **Wave 4** | `v2.49` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | `12` (slice) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | Prefill-only | Done | `0.8458` | `0.3333` | **`3.72s`** | Faster than `v2.46`, same `probe=off` citation drop |
| **Wave 4** | **🎄 `v2.48`** | `qwen3:1.7b` | `12` (slice) | **Teacher ON** | Legacy | **Teacher ON** | **Teacher ON** | Prefill-only | **🎄🟢 Done** | **`0.9042`** | `0.3333` | **`3.87s`** | 🎄 First `3–4s` `>0.90` draft (`QA 1.0`, `Add 1.0`, `set3 0.975`) |
| **Wave 4** | `v2.47` | `qwen4:35b-a3b` | `12` (slice) | **Teacher ON** | Legacy | **Teacher ON** | **Teacher ON** | Prefill-only | Done | **`0.9833`** | `0.5000` | `11.03s` | `-5.5s` faster than `v2.39` while holding `0.9833` |
| **Wave 4b** | **🟢 `v2.50`** | `qwen3-4b-2507:cpt-expB-dpo-q4km` | `12` -> **`90`** | **Teacher ON** | Legacy | **Teacher ON** | **Teacher ON** | Prefill-only | **🟢 Done** | **`0.9781`** | `0.3750` | **`6.53s`** | 🟢 Top small-model slice winner (`>=0.969` on all 4 datasets!) -> Running Full 90 |
| **Wave 4b** | `v2.51` | `qwen4:35b-a3b` | `12` (slice) | **Teacher ON** | Legacy | **Teacher ON** | **Teacher ON** | Prefill-only | Done | **`0.9507`** | `0.6667` | `13.03s` | Higher citation than `v2.47`, slower (`+2.0s`) |
| **Wave 4b** | `v2.52` | `qwen3:1.7b` | `12` (slice) | **Teacher ON** | Legacy | **Teacher ON** | **Teacher ON** | Prefill-only | Done | `0.7917` | `0.5000` | `4.31s` | `probe=on` helped citations (`0.50`) but hurt 1.7B score (`0.792` vs `v2.48` `0.904`) |
| **Full 90** | `v2.51` | `qwen4:35b-a3b` | **`90`** (4 datasets) | **Teacher ON** | Legacy scenes | **Teacher ON** | **Teacher ON** | Prefill-only | **🏆 Audited Winner** | **`0.9570`** (aud `0.9037`) | **`0.7667`** (aud `0.872–0.933`) | `10.97s` | 🏆 **TOP WINNER (Step 7 Audited)**: beats v2.34 by `+0.0565` corr & `-2.31s`; `$0.00/Q`; QA `0.9690@8.62s`, Add.Q `0.9273`, set3 `0.9789`, right-set-3 `0.9415` |
| **Full 90** | `v2.51` + Luna | `gpt-6-luna` (`none`) | **`90`** (4 datasets) | **Teacher ON** | Legacy scenes | **Teacher ON** | **Teacher ON** | Prefill-only | Audited (`$0.043`) | `0.8547` (aud `0.8234`) | `0.6222` (aud `0.817–0.978`) | **`4.03s`** | 5-pillar audited (`v2.51-gpt-6-luna-step7-deep-audit.md`): `2.7×` faster than 35B, `$0.00047/Q`, only `3/90` hallucinations, beats `v2.47` audited (`+2.4 pp`) |
| **Full 90** | `v2.54` | `qwen4:35b-a3b` | **`90`** (4 datasets) | **Teacher ON** | Legacy scenes | **Teacher ON** | **Teacher ON** | Prefill-only | Done | `0.9304` | `0.7556` | `12.29s` | Wave 5 winner; strictly dominated by `v2.51` on all 3 axes (`-0.0266` corr, `-0.0111` cit, `+1.32s`) |
| **Full 90** | `v2.47` | `qwen4:35b-a3b` | **`90`** (4 datasets) | **Teacher ON** | Legacy scenes | **Teacher ON** | **Teacher ON** | Prefill-only | 🟢 Done | **`0.9252`** (aud `0.7994`) | `0.7056` (aud `0.800–0.939`) | **`9.44s`** | 🟢 Beats v2.34 by `+0.0247` corr & `-3.84s`; audited `-10.4 pp` below `v2.51` |
| **Full 90** | `v2.48` | `qwen3:1.7b` | **`90`** (4 datasets) | **Teacher ON** | Legacy scenes | **Teacher ON** | **Teacher ON** | Prefill-only | Done | `0.7818` (aud `0.5741`) | `0.4556` (aud `0.456–0.744`) | **`2.92s`** | Fastest local but collapses to `0.5741` audited |
| **Full 90** | `v2.50` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | **`90`** (4 datasets) | **Teacher ON** | Legacy scenes | **Teacher ON** | **Teacher ON** | Prefill-only | Done | `0.7705` (aud `0.6857`) | `0.5889` (aud `0.644–0.811`) | `5.08s` | CPT-4b Full-90 underperforms vs subset12 (`0.9781`) |
| **Full 90** | `v2.43` | `qwen3-4b-2507:cpt-expB-dpo-q4km` | **`90`** (4 datasets) | **Teacher ON** | **Teacher ON** | **Teacher ON** | **Teacher ON** | Open | Done | `0.7619` (aud `0.7142`) | `0.6222` (aud `0.678–0.794`) | `5.31s` | Best small model under audit (`0.7142`) |
| **Full 90** | `v2.34` (baseline) | `qwen4:35b-a3b` | **`90`** (4 datasets) | OFF | Legacy | OFF | OFF | Closed | Released | `0.9005` | `0.7556` | `13.28s` | Released default control (untouched) |

## Wave 5c — Mixed12 Concise 35B Screen

| Pipeline | Correctness | Citation | Latency | Gate result |
| --- | ---: | ---: | ---: | --- |
| `v2.51` | `0.9076` | `0.7083` | `9.82s` | Full-90 score baseline; mixed12 diagnostic |
| `v2.54` | `0.9090` | `0.7500` | `10.38s` | Citation improved; latency/score miss |
| `v2.56` | `0.8604` | `0.7083` | `9.66s` | Speed met; correctness/citation miss |
| `v2.57` | `0.6965` | `0.8333` | `7.14s` | Fastest; correctness rejection |

Both new drafts ran sequentially on the same 12 mixed12 IDs with `--confirm-eval`. No Full-90 run was performed. A repeated v2.54 control varied (`0.8792` correctness / `0.8333` citation / `11.63s`), so mixed12 results are diagnostic rather than promotion evidence.

## Index Visualizer Naming Reference (`http://127.0.0.1:8765`)

| Visualizer Index Label | Version Tab & Route | `server.py` Flag / Source | Experiment Touchpoints & Current State |
|---|---|---|---|
| **Entity cards** | `Legacy`: `/entity-cards`<br>`Teacher-Generated`: `/entity-cards?version=teacher` | `--teacher-entity-index` (`ec2_0b9d2d5d...`) | **Phase 4 & 4.5 DONE (Live, HTTP 200 `/api/index?version=teacher`)**: `155` audited canonical cards (`325` projected nodes), `91.03%` quote match, `0` self-loops; wired into `v2.35`, `v2.39`–`v2.48` |
| **Extracted Events** | `Legacy`: `/extracted-events`<br>`Teacher-Generated`: `/extracted-events?version=teacher` | `--teacher-events` (`timeline-events.json`) | **Phase 3 & 4.5 DONE (Live, HTTP 200 `/api/events?version=teacher`)**: `117` audited major plot events; wired into `v2.37`, `v2.39`–`v2.48` |
| **Hierarchical Summaries** | `Teacher-Generated` only: `/hierarchical-summaries?version=teacher` | `--teacher-hierarchy` (`hierarchy.json`) | **Phase 3 & 4.5 DONE (Live, HTTP 200 `/api/hierarchy?version=teacher`)**: audited corpus arcs, 3 doc summaries/plotlines/subplots/reversals, 95 chapters, 358 scenes; wired into `v2.38`, `v2.39`–`v2.48` |
| **Scene Summary Embeddings** | `Legacy`: `/scene-summary-embeddings`<br>`Teacher-Generated`: `/scene-summary-embeddings?version=teacher` | `--teacher-scenes` (`teacher_scenes_5359480156b5`) | **Phase 4.6 DONE (Live, HTTP 200 `/api/scenes?version=teacher` & `/api/scene-map?version=teacher`)**: `358` audited scenes embedded in Qdrant; wired into `v2.36`, `v2.39`–`v2.45` (Wave 4 tests Legacy vs Teacher scenes) |
| **Passage Embeddings** | `Legacy` only: `/passage-embeddings` | Existing Qdrant passage collection | **Untouched** (read-only grounding source via `passages-v2.34.json`) |
| **Keyword & Name Lookup** | `Legacy` only: `/keyword-name-lookup` | Existing lexical/name lookup | **Untouched** |
| **Contextual Passage Embeddings** | `Legacy` only: `/contextual-passage-embeddings` | Existing contextual embeddings | **Untouched** |
| **Model Chat** | `Legacy` only: `/model-chat` | `--chat-model` | **Untouched** (optional **Phase 7** tuned student chat target) |
