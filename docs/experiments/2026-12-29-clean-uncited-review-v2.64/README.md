# Controlled Experiment: Clean Uncited Review & Abstention Handling (`v2.64`)

**Date:** 2026-12-29  
**Baseline:** Released default `v2.59` (`qwen4:35b-a3b`, `pipeline-v2.59-6453aea9`) — left untouched as default.  
**Candidate:** Draft `v2.64` (`draft-v2.64-667b924d`) extending `v2.59` with opt-in corpus-agnostic flag `clean_uncited_review: true`.

## 1. Root Cause & Motivation

Live interactive UI traces (`49478db434a66f58fc020d73bcbe24ce` `"how can you help me?"`, `ed4dd46ca382d0278eccd4f7980c232d` `"What is this about?"`, `978c5f428b356ac3217cdcfe2574e9d3` `"What is your cutoff date?"`) showed repeated visible turn overwrites and degraded Turn-3 answers caused by three defects in uncited plain-text review:

1. **No bypass for meta / help / clarification replies** (`maybe_review_native_plain_text`): Gate #6 (`no tool nudge`) rejected every uncited plain-text reply not matching `_looks_like_abstention`, looping meta/help replies through 2 nudges until `final_turn_warning` forced irrelevant `[xxxxxxxx]` citations on Turn 3.
2. **Contractions missing from abstention detection**: Turn-1 refusals such as *"I can't answer that question… I don't have information…"* missed `_ABSTAIN`, causing redundant `no tool nudge` turns.
3. **Generic filler words in `_evidence_matches_question_terms`**: Pronouns/filler words (e.g. `"your"`) were not filtered locally, allowing `"your"` + `"date"` in `"What is your cutoff date?"` to match a passage mentioning a `"date book"` and trigger a wasted `abstention synthesis` overwrite that reverted back to Turn 1 and degraded TTFT to `buffered`.

All three improvements were isolated behind a single corpus-agnostic opt-in flag (`clean_uncited_review`, default `False`), keeping released `v2.16`–`v2.59` unchanged and guarding against leaked internal scratchpad text (`_LEAKED_THOUGHT_RE`) and cited-answer false positives.

## 2. Step 1: Isolation Screening on `v2.51` (Warm-Up + `cache_mode="bypass"`)

| Question | Baseline (`v2.51`) | Fix 1 (Meta/Clarify) | Fix 2 (Stuck Repeat) | Fix 3 (Stopword Match) |
|---|---|---|---|---|
| `how can you help me?` | 2t, 1 wipe, 9.18s (`f170950dfa`) | **1t, 0 wipes, 4.49s** (`9e06d1cc4c`) | 2t, 1 wipe, 6.67s (`7ef6549c3c`) | 3t, 2 wipes, 9.83s (`a46c12be60`) |
| `What is this about?` | 3t, 2 wipes, 9.80s (`af9950720e`) | **1t, 0 wipes, 1.76s** (`cacd58b1cf`) | 3t, 2 wipes, 8.89s (`d76c17627e`) | 3t, 2 wipes, 8.28s (`3d8a8a367d`) |
| `What is your cutoff date?` | 2t + synth, 2 wipes, 6.77s, `buffered` (`2f842e4fd8`) | 1t, 0 wipes, 2.96s (`cccfdb1862`) | 1t + synth, 1 wipe, 4.46s (`0847dfce12`) | **2t, 0 synth, 1 wipe, 4.67s, `measured`** (`04af2ba273`) |
| `summary?` *(guard)* | 3t, 2 wipes, 12.61s, `[E1–E3]` (`71313ae6ed`) | 1t, 0 wipes, 3.93s *(leaked thought line)* (`3c1c7f9e9a`) | 3t, 2 wipes, 14.38s (`1af40f00eb`) | 3t, 2 wipes, 11.53s (`2d4217ca32`) |
| `Who is Lisbeth Salander's father?` | 1t, 0 wipes, 6.27s, `[E1–E4]` (`9592c75d03`) | 1t, 0 wipes, 4.93s, `[E1–E6]` (`132b856b73`) | 1t, 0 wipes, 7.61s, `[E1–E5]` (`bf32980c8e`) | 1t, 0 wipes, 4.79s, `[E1–E5]` (`1217292856`) |

Fix 2 was dropped (weak on rephrased Turn 2 and still caused 1 visible wipe). A leaked-thought guard (`_LEAKED_THOUGHT_RE`) and natural contraction abstentions were added to Fix 1 + Fix 3.

## 3. Step 2: Combination Screening on Current Default `v2.59` (`cache_mode="bypass"`)

| Question | `v2.59` Baseline | `Fix 1 + Fix 3` | **`Fix 1 + Fix 3 + Contractions` (`v2.64`)** |
|---|---|---|---|
| `how can you help me?` | 3t, 2 wipes, 10.97s, TTFT 8.67s (`f6b1ad8a0e`) | 1t, 0 wipes, 4.88s (`5a1e67c937`) | **1t, 0 wipes, 5.01s (-54%), TTFT 3.09s** (`8712a8ea25`) |
| `What is this about?` | 2t, 1 wipe, 9.19s, TTFT 5.98s (`cef252c5ba`) | 1t, 0 wipes, 5.98s (`9f474c828a`) | **1t, 0 wipes, 5.13s (-44%), TTFT 2.25s** (`664ed05eaf`) |
| `What is your cutoff date?` | 3t + synth, 3 wipes, 7.74s, `buffered` (`bbccf3a027`) | 3t, 2 wipes, 4.50s (`74a45f97df`) | **1t, 0 wipes, 1.97s (-75%), TTFT 0.72s** (`2b96303ae4`) |
| `what is 2 + 2 = ?` | 1t, 0 wipes, 2.86s (`2a89e88551`) | 1t, 0 wipes, 1.11s (`6f0373df8e`) | **1t, 0 wipes, 1.10s, TTFT 0.94s** (`1e35bf882e`) |
| `summary?` | 1t, 0 wipes, 7.11s, `[E1–E4]` (`2ae56b2360`) | 1t, 0 wipes, 6.10s, `[E1–E5]` (`54815b7f8d`) | **1t, 0 wipes, 6.30s, `[E1–E4]`** (`23a8c0f8ae`) |
| `Who is Lisbeth Salander's father?` | 1t, 0 wipes, 7.58s, `[E1–E6]` (`4229fb7c16`) | 1t, 0 wipes, 4.63s, `[E1–E6]` (`1ebcfb2028`) | **1t, 0 wipes, 4.66s, `[E1–E6]`** (`8032c91d02`) |

## 4. Step 3: Full-90 Four-Dataset Validation (`v2.64` vs `v2.59`)

Ran all 4 Millennium datasets (90 items, `cache_mode="refresh"`, `answer_correctness_v2`, warmed up inside one container, logged to Langfuse):

| Dataset | `v2.64` Execution ID | Items | `v2.59` Score | **`v2.64` Score** | Score Δ | **`v2.64` Citation Support** | `v2.59` Mean Lat | **`v2.64` Mean Lat** | `v2.59` TTFT | **`v2.64` TTFT** | `v2.59` Tools | **`v2.64` Tools** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `QA.csv` | `b668aa82-579c-4ebc-900a-ee8fffb0f7fd` | 36 | 0.9377 | **0.9405** | +0.0028 | 0.8056 | 8.685s | **8.256s** | 5.910s | **5.602s** | 1.53 | 1.56 |
| `Additional Questions` | `c335b824-7afe-4c55-a5a3-2a3558458a72` | 11 | 0.8591 | **0.8932** | +0.0341 | 0.9091 | 14.315s | **13.526s** | 9.757s | **9.243s** | 3.55 | **3.27** |
| `set3` | `2cb0a928-eeda-4f4b-b287-e8734058ef23` | 15 | 0.9722 | **0.9589** | -0.0133 | 0.7333 | 13.655s | 15.205s | 8.356s | 9.654s | 2.93 | 3.73 |
| `right-set-3` | `ed74c546-ec2d-4b5b-82b4-7ae4676ce9f6` | 28 | 0.9644 | **0.9765** | +0.0121 | 0.7857 | 11.470s | 12.846s | 6.672s | 7.767s | 2.36 | 2.68 |
| **Total (90)** | — | **90** | **0.9422** | **0.9490** | **+0.0068** | **0.8000** | **11.068s** | **11.486s** | **7.038s** | **7.416s** | **2.27** | **2.48** |

- **Median Latency (90):** `11.32s` vs `v2.59` `11.57s` (`-0.25s`)
- **P95 Latency (90):** `20.09s`
- **Live TTFT Coverage:** `89/90` measured (`1/90` deterministic no-LLM false-premise shortcut in `QA.csv`; `0/90` buffered)
- **Failures / Eval Failures:** `0/90` / `0/90`
- **Uncited-review false positives:** `0/90` — the only 3 uncited items across all 90 questions were intentional out-of-corpus `QA.csv` abstentions (`b02fc4c3` solar eclipse 1.16s, `05939427` Mona Lisa 1.84s, `08f5075a` table salt 1.09s), all scoring `1.0` with `prefilled abstention synthesis skipped`.

## 5. Verification & Release

- Release seal (`pipelines.sha256`): `ab5ca100ec696acfc2163afef91137af6329da33e7783e2b1b8f388e317cdb44`; all earlier seals unchanged.
- Promoted **`v2.64`** to `status: "released"` and catalog default (plus Oracle Express proxy `frontends/millennium/server/questions.js`) on 2026-12-29 after explicit user approval.
- Generated settings (`docs/langgraph-pipeline-settings.md`) and execution graph (`docs/langgraph-execution-graph.md`, signature `v2.64 released default`) regenerated and pass `--check`.
- Python verification: 207/207 tests passed (`test_agent_graph`, `test_current_contract`, `test_graph_integration`, `test_latency_optimizations`, `test_pipeline_drafts`, `test_pipelines`, `test_teacher_rag_wiring`, `test_settings_definitions`, `test_agent_execution_contract`, `test_answering_streaming`, `test_ttft`, `test_keep_alive`, `test_semantic_cache`).
- Frontend verification: 18/18 server tests and 27/27 UI Vitest tests passed.
