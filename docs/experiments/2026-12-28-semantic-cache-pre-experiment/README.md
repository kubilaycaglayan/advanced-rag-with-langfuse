# Semantic Cache Pre-Experiment (Offline, Read-Only), 2026-12-28

Offline pre-experiment testing a **100% corpus-agnostic, tiered question similarity function** against all locally available question datasets across **two corpora** (`millennium` and `thealienist`).

**Isolation guarantee:** Pure local Python on CPU (`CUDA/HIP/ROCR_VISIBLE_DEVICES=""`, `OMP/MKL/OPENBLAS_NUM_THREADS=4`, `nice -n 19`). Zero interaction with running Langfuse experiments, Redis, Qdrant, Ollama, or Docker containers.

## Datasets & Evaluation Scope

| Corpus | Source | Real Questions | All-Pairs Audit (`N*(N-1)/2`) | Auto-Built Lexicon |
| --- | --- | ---: | ---: | --- |
| `millennium` | `QA.csv` (36), `Additional Questions` (9), `set3` (15), `right-set-3` (28) | 88 | 3,828 | 173 safe aliases, 9,530 lowercase vocab words |
| `thealienist` | `set-1.csv` (14) | 14 | 91 | 129 safe aliases, 6,404 lowercase vocab words |
| **Total** | **5 datasets across 2 corpora** | **102** | **3,919** | Built automatically from `cards.json` (`entity-claims-v2` + passage text) |

Evaluation suites:
1. **All-Pairs Real Dataset Audit (3,919 pairs):** Every question compared against every other real question in the same corpus to detect cross-question false positives.
2. **Automated Mutation Suite (541 pairs):** Mechanically generated across all 102 questions — 353 True Positives (`case/punct`, `polite wrapper`, `entity alias swap`, `1-edit entity typo`) and 188 Adversarial Hard Negatives (`entity swap`, `negation flip`, `intent flip`, `active/passive voice flip`, `kinship/role swap`).
3. **Curated Realistic Suite (46 pairs):** 27 True Positives (all 5 user examples + natural human paraphrases across both corpora) and 19 Hard-Negative Traps (real confusable pairs like `"slander"` vs `"salander"`, singular vs plural fake identity, `"Who saved John?"` vs `"Who did John save?"`, twin brothers in *The Alienist*).

## Variants Compared

- **`Raw cos >= 0.85` (Naive Baseline):** Raw `multi-qa-MiniLM-L6-cos-v1` cosine similarity without canonicalization or guards.
- **`Phase 1` (Tier 0 + Tier 1 only):** Surface normalization + corpus-agnostic entity canonicalization + lowercase-guarded 1-edit typo fix + adjacent-token merge. **Zero ML inference at lookup time.**
- **`Phase 2a` (Phase 1 + Tier 2 Slotted `>= 0.90` + Hard Guards):** Adds entity-slotted `multi-qa-MiniLM-L6-cos-v1` cosine similarity (`person1`, `person2`, …) gated by entity-set, intent, polarity, number/ordinal, active/passive voice, and kinship/role guards. **Zero new models.**
- **`Phase 2b` (Phase 1 + Tier 2 Slotted `>= 0.72` + Hard Guards + Bidirectional NLI):** Adds `cross-encoder/nli-deberta-v3-xsmall` requiring `min(P(A⇒B), P(B⇒A)) >= 0.70`.
- **`Phase 2c` (Phase 1 + Tier 2 Slotted `>= 0.72` + Hard Guards + QQP):** Adds `cross-encoder/quora-distilroberta-base` requiring `min(QQP(A,B), QQP(B,A)) >= 0.85`.
- **`Phase 2d` (Combo NLI + QQP):** Requires both `NLI >= 0.65` and `QQP >= 0.80`.

## Headline Results (`v2`, after fixing 3 bugs discovered in `v1`)

### Overall Across All 587 Mutation & Curated Pairs + 3,919 Real Pairs

| Variant | All-Pairs Real Hits (FP / Total) | All-Cases Precision | All-Cases Recall | All-Cases FPR | Curated Precision | Curated Recall | Curated FP / 19 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `Raw cos >= 0.85` (naive) | 4 FP / 6 hits | 64.27% | 65.79% | **67.15%** (139 FP) | 50.00% | 22.22% | 6 / 19 |
| **`Phase 1` (Tier 0+1 only)** | **0 FP / 0 hits** | **100.00%** | **95.53%** | **0.00%** (0 FP) | **100.00%** | 37.04% | **0 / 19** |
| **`Phase 2a` (+ Slotted `>=0.90` + Guards)** | **0 FP / 1 hit** | **100.00%** | **96.84%** | **0.00%** (0 FP) | **100.00%** | 55.56% | **0 / 19** |
| **`Phase 2b` (+ Bidirectional NLI)** | **0 FP / 2 hits** | **100.00%** | **97.63%** | **0.00%** (0 FP) | **100.00%** | **66.67%** | **0 / 19** |
| `Phase 2c` (+ QQP) | 0 FP / 3 hits | 99.73% | 98.16% | 0.48% (1 FP) | 95.24% | 74.07% | 1 / 19 |
| **`Phase 2d` (+ NLI & QQP Combo)** | **0 FP / 2 hits** | **100.00%** | **97.63%** | **0.00%** (0 FP) | **100.00%** | **66.67%** | **0 / 19** |

> **All-Pairs Real Dataset Hits Audit (out of 3,919 real pairs):**
> - Naive `Raw cos >= 0.85` triggered **4 harmful false positives** on real dataset questions:
>   1. `"Why does Salander first go to Bjurman for money?"` ↔ `"What does Salander ultimately demand from Bjurman?"` (`raw=0.868`)
>   2. `"Who is Lisbeth Salander?"` ↔ `"Who is Lisbeth Salander's father?"` (`raw=0.865`)
>   3. `"Who is Lisbeth Salander?"` ↔ `"What is Lisbeth Salander known for?"` (`raw=0.925`)
>   4. `"How Mikale knows that Salander is a hacker?"` ↔ `"Is Salander a hacker?"` (`raw=0.865`)
> - `Phase 2b / 2d` triggered **0 false positives** and caught **2 genuine duplicate pairs** already present across datasets:
>   1. `"How does Gottfried Vanger die?"` (`QA.csv`) ↔ `"How Gottfried died?"` (`set3`)
>   2. `"How does Gottfried Vanger die?"` (`QA.csv`) ↔ `"How Gottfried really died?"` (`set3`)
> - `Phase 2c` also caught the 3rd duplicate (`"How Gottfried died?"` ↔ `"How Gottfried really died?"`), while scoring 1 curated false positive (`"What is Salander's fake identity?"` ↔ `"What fake identities did Salander use throughout the story?"`, which bidirectional NLI rejected at `0.0097`).

### Category Breakdown (`v2`, 587 Cases)

| Category | Expected | Total | `Raw >=0.85` | `Phase 1` | `Phase 2a` | `Phase 2b (NLI)` | `Phase 2c (QQP)` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `TP_M1_case_punct` | HIT | 102 | 102 | **102** | **102** | **102** | **102** |
| `TP_M2_polite_wrap` | HIT | 102 | 102 | **102** | **102** | **102** | **102** |
| `TP_M3_entity_alias` | HIT | 75 | 23 | **75** | **75** | **75** | **75** |
| `TP_M4_entity_typo` | HIT | 74 | 17 | **74** | **74** | **74** | **74** |
| `CUR_TP_user_example` | HIT | 5 | 2 | **5** | **5** | **5** | **5** |
| `CUR_TP_paraphrase_alienist` | HIT | 8 | 0 | 5 | 6 | 6 | 6 |
| `CUR_TP_paraphrase` (Millennium) | HIT | 14 | 4 | 0 | 4 | 7 | 9 |
| `HN_N1_entity_swap` | MISS | 77 | 23 FP | **0 FP** | **0 FP** | **0 FP** | **0 FP** |
| `HN_N2_negation_flip` | MISS | 59 | 59 FP | **0 FP** | **0 FP** | **0 FP** | **0 FP** |
| `HN_N3_intent_flip` | MISS | 45 | 44 FP | **0 FP** | **0 FP** | **0 FP** | **0 FP** |
| `HN_N4_voice_flip` | MISS | 4 | 4 FP | **0 FP** | **0 FP** | **0 FP** | **0 FP** |
| `HN_N5_role_swap` | MISS | 3 | 3 FP | **0 FP** | **0 FP** | **0 FP** | **0 FP** |
| `CUR_HN_trap` (Millennium) | MISS | 15 | 5 FP | **0 FP** | **0 FP** | **0 FP** | 1 FP |
| `CUR_HN_trap_alienist` | MISS | 4 | 1 FP | **0 FP** | **0 FP** | **0 FP** | **0 FP** |

### Warm CPU Latency Profile (4 CPU Threads, Unquantized FP32)

| Stage | Median | P95 | Notes |
| --- | ---: | ---: | --- |
| Tier 0 + Tier 1 (`parse_query` canonicalize + typo fix) | **0.020 ms** | **0.031 ms** | Pure Python; +~0.06 ms Redis `GET` → **< 0.1 ms total** |
| Tier 2 (`multi-qa-MiniLM-L6-cos-v1` single encode) | **3.09 ms** | **3.56 ms** | Already loaded by the pipeline; +~0.03–2 ms vector search |
| Tier 3a (`nli-deberta-v3-xsmall`, bidirectional 2-pair batch) | **16.22 ms** | **19.71 ms** | FP32; ONNX INT8 expected ~8–12 ms |
| Tier 3b (`quora-distilroberta-base`, 1 pair) | **10.63 ms** | **11.11 ms** | FP32 |

## Real Bugs Caught & Fixed During Pre-Experiment (`v1` → `v2`)

Running the pre-experiment immediately surfaced **4 real bugs** before writing any production code (initial run preserved in `results_v1.json`):

1. **Duplicate surname after 1-edit first-name typo (`v1` `TP_M4_entity_typo`: 55/74 → `v2`: 74/74):**
   - In `v1`, `"How does Gtotfried Vanger die?"` expanded `gtotfried` → `gottfried vanger` while leaving the adjacent `vanger`, producing `"how does gottfried vanger vanger die"` (and `"Lsibeth Salander"` → `"lisbeth salander lisbeth salander"`).
   - Fixed corpus-agnostically by collapsing adjacent identical entity tags and absorbing adjacent plain tokens that are already parts of the neighboring entity tag.
2. **Active/passive voice reversal when entities aren't immediately adjacent or are ambiguous (`v1` `HN_N4_voice_flip`: 2/4 FP → `v2`: 0/4 FP):**
   - In `v1`, `"Who murdered journalist Dag Svensson and his partner Mia Johansson?"` vs `"Who did journalist Dag Svensson and his partner Mia Johansson murder?"` fooled **both** NLI (`0.990`) and QQP (`0.989`), and `"Who saved John?"` vs `"Who did John save?"` fooled NLI (`0.908`).
   - Fixed corpus-agnostically by checking surface `WHO` auxiliary inversion (`^who (did|does|do|will|would|could|has|have|had)\b` vs `^who <verb>`), independent of entity slotting.
3. **`WHO` target role mismatch (`"Who is Lisbeth Salander?"` vs `"Who is Lisbeth Salander's father?"`):**
   - Fixed by requiring exact `relation_roles` equality on `WHO_OR_NAME` questions.
4. **OpenMP thread oversubscription on CPU:**
   - Leaving `OMP_NUM_THREADS` unset on a 32-core host caused massive spin-wait contention (`2631%` CPU, >120 s stall). Setting `OMP_NUM_THREADS=4` / `MKL_NUM_THREADS=4` / `OPENBLAS_NUM_THREADS=4` brought the entire 3,919-pair + 587-case suite down to **5.62 seconds** and single-query embedding to **3.09 ms**.

## Remaining Limitations & Safe Misses (Observed in `v2`)

The 9 missed curated paraphrases in `Phase 2b (NLI)` all failed closed safely rather than causing false positives:
- Extra contextual entity on one side (`"Sahlgrenska Hospital"` vs `"the hospital"`, `"Lisbeth Salander's former guardian, Holger Palmgren"` vs `"Holger Palmgren"`).
- Cross-intent paraphrases (`"How is Laszlo's physical appearance?"` `HOW` vs `"What does Dr. Kreizler look like?"` `WHAT`).
- Descriptive appositive role word on one side (`"journalist Dag Svensson and his partner Mia Johansson"` vs `"Dag and Mia"` tripped `who_role_mismatch` on `partner`).
- Strict NLI conservatism on looser paraphrases (`"have affair"` vs `"have a romantic relationship"`, `"how many months"` vs `"how long"`, `"defected"` vs `"injure"`).

## Recommendation Based on Measured Evidence

- **Ship Phase 1 (`< 0.1 ms`, 100% precision, 100% recall on case/punct/polite/alias/1-edit typo)** immediately as a low-risk, zero-model upgrade — or **Phase 1 + Phase 2a (`~3.2 ms`, still zero new models, 100% precision, 96.8% overall recall / 55.6% curated recall)**.
- **Gate Phase 2b (`+nli-deberta-v3-xsmall`, `~19 ms`, 100% precision, 66.7% curated recall)** behind shadow-mode Langfuse logging first before enabling live serving.

## Files in This Experiment

- `run_pre_experiment.py` — reproducible offline evaluation harness
- `results_v1.json` — initial prototype results (before the 3 bug fixes)
- `results.json` — final `v2` results with per-pair scores, tier decisions, and latency timings
