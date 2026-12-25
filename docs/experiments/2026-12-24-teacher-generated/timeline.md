# Teacher-Generated Global Indexes — Plan & Progress Timeline

**Updated:** 2026-12-25 00:49 UTC  
**Baseline pipeline:** `v2.34` (released default, untouched)  
**Target:** High-accuracy, quote-grounded, entailment-verified global indexes built offline by `qwen4:35b-a3b` for small-model RAG (`qwen3:4b-instruct-2507-q4_K_M`, `qwen3:8b` fallback).

## General Plan Layout

```mermaid
flowchart TD
    subgraph sig["Experiment Roadmap — v2.34 baseline -> Teacher-Generated Global Indexes"]
        direction TB

        subgraph done_base["1. Baselines & Tooling"]
            S0["[DONE] Stage 0: Full-Context Teacher Upper Bound\nqwen4:35b-a3b think=low, temp=1 -> 0.9900 (90/90)"]
            S1["[DONE] Stage 1: Student 4b Baseline + Failure Audit\nv2.34 + qwen3:4b -> 0.5883 at 3.46s (43 low items)"]
            VIS["[DONE] Parallel Track: Index Visualizer Tabs\nLegacy vs Teacher-Generated UI on :8765"]
            S2["[DONE] Stage 2: Pilot Harness & Multi-Core Grounder\nPass 1/2/3 pipeline + 4s parallel quote grounder"]
        end

        subgraph v1_track["2. First Generation Pass (748k think=off -> Superseded)"]
            S3A["[ISSUES] Stage 3a v1: Full Entity Cards\n0.8839 match; cross-book role conflations"]
            S3B["[DONE - DIAGNOSTIC] Stage 3b: 10-Item 4b Sanity Check\nFound v2.34 disables entity_card & skips v2 prefill"]
            S4A["[ISSUES] Stage 4a v1: Timeline (4 reruns)\n0.923 quote match but false facts & missed core plots"]
            S4B["[STOPPED] Stage 4b v1: Summaries\nHalted early before repeating think=off errors"]
        end

        subgraph reset_now["3. Index-Quality Reset — Active Now"]
            P1["[NOW] Phase 1: Single-Doc Pilot (Doc 2)\nPer-doc ~250k KV + think=low + temp=1 + qwen3:8b entailment gate"]
            P2["[NEXT] Phase 2: Independent Pilot Audit\nVerify attempt-1 quote match, entailment pass rate & plot accuracy"]
        end

        subgraph index_scale["4. Full Clean Index Build — Next"]
            P3["[NEXT] Phase 3: Clean Timeline & Hierarchical Summaries\nPer-doc extraction across all docs + cross-doc corpus arcs + scene collection"]
            P4["[NEXT] Phase 4: Clean Entity Cards & Relationship Graph\nPer-doc extraction + cross-doc merge + entailment gate -> publish :8765"]
        end

        subgraph rag_later["5. RAG Pipeline Wiring & Evaluation — Later"]
            P5["[LATER] Phase 5: Opt-in RAG Pipeline Wiring\nExpose entity-claims-v2 prefill, timeline & teacher scenes (keep v2.34 intact)"]
            P6["[LATER] Phase 6: 90-Item Langfuse A/B Evaluations\nMeasure qwen3:4b (and 8b fallback) lift one index at a time"]
            P7["[LATER - OPTIONAL] Phase 7: Targeted Student Tuning\nFocused SFT/DPO only if behavioral/citation gaps remain"]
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
        P4 --> P5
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

    class S0,S1,VIS,S2,S3B done
    class S3A,S4A issue
    class S4B stopped
    class P1 active
    class P2,P3,P4 next
    class P5,P6,P7 later
```

## Status Legend & Step Breakdown

| Status | Step | What Happened / What Comes Next |
|---|---|---|
| **DONE** | **Stage 0 & Stage 1** | Verified teacher upper bound (`0.9900`, `34.11 s`) and student `qwen3:4b` `v2.34` baseline (`0.5883`, `3.46 s`), plus 43-item failure audit (`stage1-audit/4b-baseline-failure-audit.md`) and initial KV freeze (`stage1-kv-freeze.md`). |
| **DONE** | **Visualizer Tabs & Stage 2 Harness** | Added read-only `Legacy` / `Teacher-Generated` version tabs on `:8765`, resumable extraction ledgers, and 4-second multi-core quote grounding (`5f41b54`). |
| **ISSUES** | **Stage 3a v1 & Stage 4a v1** | Built full entity cards (`ec2_a7a2849d...`, `0.8839`) and timeline (`events.json`, `0.923`), but audit uncovered severe factual errors (cross-book entity conflations, false deaths, reversed actions, missed core plots) and repeated middle-book reruns caused by `enable_thinking=false` + `temp=0` + `repeat_penalty=1.05` over 748k tokens. |
| **DONE (DIAGNOSTIC)** | **Stage 3b 10-Item Sanity Check** | Confirmed `v2.34` sets `disable_unused_indexes: true` and skips `entity-claims-v2` in Turn-1 prefill; pipeline wiring is intentionally deferred until the indexes themselves are clean. |
| **STOPPED** | **Stage 4b v1 Summaries** | Aborted early so we do not generate another index on the broken `748k think=off` setup. |
| **NOW** | **Phase 1: Single-Doc Pilot (Doc 2)** | `teacher-gen:perdoc-pilot` committed per-document context mode + `think="low"` + `qwen3:8b` entailment verifier (`4317e00`) and is running the Document 2 Timeline + Summaries pilot (`~250k` ctx, MTP, `temp=1.0`, no `repeat_penalty`). |
| **NEXT** | **Phase 2: Pilot Audit** | Independently verify attempt-1 quote match, reasoning overhead, decode speed, entailment `supported / contradicted / unsupported` rates, and factual accuracy on Document 2. |
| **NEXT** | **Phase 3: Full Clean Timeline & Summaries** | Once Phase 2 passes, run per-document Timeline + Hierarchical Summaries across all documents, add cross-document corpus arcs, and build the versioned teacher scene collection. |
| **NEXT** | **Phase 4: Clean Entity Cards & Publish** | Rebuild entity cards + global relationships using the validated per-doc `think="low"` + entailment pipeline, merge across documents, and publish all audited artifacts to `:8765`. |
| **LATER** | **Phase 5–7: RAG Wiring, Langfuse Eval & Optional Tuning** | Wire the verified indexes into an opt-in RAG pipeline (leaving `v2.34` untouched), run 90-item `qwen3:4b` / `qwen3:8b` Langfuse A/B evals one index at a time, and run targeted student tuning only if gaps remain. |
