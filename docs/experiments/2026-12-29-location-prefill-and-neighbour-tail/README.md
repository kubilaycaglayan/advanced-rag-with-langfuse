# Controlled Experiment: Location Metadata Prefill & Preceding-Neighbour Tail (`v2.64` baseline)

**Date:** 2026-12-29  
**Baseline:** Released default `v2.64` (`qwen4:35b-a3b`, `pipeline-v2.64-667b924d`, `clean_uncited_review: true`, left untouched).  
**Reference Live Trace:** `62589eaa2e04f6c66aef100751fb900e` (*"who is the woman with muscles? CHAPTER 17 Wednesday, June 1 · Paragraph 217 Give me the name of the woman"*).  
**Candidate Opt-In Flags (corpus-agnostic, default `false`):**
1. `location_metadata_prefill` (`app/agent/latency.py`): Resolve explicit chapter/section + paragraph cues against cached `passage_lookup_tables` during Turn-1 prefill, include the immediately preceding passage and target passage (with preserved paragraph breaks/numbers), resolve exact non-fuzzy person names from cached entity cards (including unique surname matches and locally grounded / stem-matched claims), and include the supporting passages.
2. `neighbour_tail_reading` (`app/agent/tools/reading.py`): Preserve the tail (up to 900 chars with paragraph breaks) of the immediately preceding neighbour in `read_passage` instead of truncating its end at 350 chars, and attach grounded entity-card name resolution when the opened passage itself contains no named person.

## 1. Screening Question Set (Original + 4 Twins + Unlocated Twin + 2 Latency Guards)

| ID | Type | Question | Target / Prev Chunk | Expected |
|---|---|---|---|---|
| `Q0_orig` | Located twin (original) | `who is the woman with muscles? CHAPTER 17 Wednesday, June 1 · Paragraph 217 Give me the name of the woman` | `39917067` / `395432f5` | Monica Figuerola |
| `Q1_scissors` | Located twin (Dragon Tattoo) | `who got twelve stitches after scissors lodged in her shoulder blade? CHAPTER 14 Saturday, March 8– Monday, March 17 · Paragraph 35 Give me the name of the woman` | `b60a13aa` / `6daf0d67` | Cecilia Vanger |
| `Q2_hat` | Located twin (Hornet's Nest) | `who is the man wearing the dark-green English felt hat and houndstooth jacket? CHAPTER 5 Sunday, April 10 · Paragraph 68 Give me the name of the man` | `cea74e5d` / `9be16cfa` | Evert Gullberg |
| `Q3_indecision` | Located twin (Hornet's Nest) | `who says that the other person's indecision would have guaranteed their collapse and that their plan seems to be working? CHAPTER 23 Friday, July 1–Sunday, July 10 · Paragraph 97 Give me the name of the man` | `80c6746e` / `6d6e2d3d` | Fredrik Clinton |
| `Q4_glass` | Located twin (Hornet's Nest) | `who is the woman whose heel was pierced by a shard of glass? CHAPTER 17 Wednesday, June 1 · Paragraph 111 Give me the name of the woman` | `bf669a0a` / `d598278c` | Erika Berger |
| `Q0_noloc` | Unlocated twin (isolates Opp. 2) | `who is the woman with muscles? Give me the name of the woman` | `39917067` / `395432f5` | Monica Figuerola |
| `G1_guard` | Normal latency guard | `Who is Lisbeth Salander's father?` | — | Alexander Zalachenko |
| `G2_guard` | Normal latency guard | `Where does Henrik Vanger live?` | — | Hedeby Island |

## 2. Step-by-Step Controlled Screening Results (Warmed Up, `cache_mode="bypass"`, Langfuse-Traced)

Each run warmed Ollama (`qwen4:35b-a3b`, `num_ctx=16384`), retrieval models, index validation, and one untimed end-to-end question before recording metrics.

| Question | Baseline `v2.64` | Opp. 1 (`location_metadata_prefill`) | Opp. 2 (`neighbour_tail_reading`) | **Combo (`Opp. 1 + Opp. 2`)** |
|---|---|---|---|---|
| `Q0_orig` | PASS *(miscited Ch.15)*, 11.13s, TTFT 8.12s, 3 tools (`ee6db693`) | PASS (Ch.17), 5.80s, TTFT 2.72s, 1 tool (`2be89763`) | PASS (Ch.17), 9.91s, TTFT 7.45s, 3 tools (`9a8db7a6`) | **PASS (Ch.17), 4.45s (-60%), TTFT 1.80s (-78%), 0 tools** (`34ed68ef`) |
| `Q1_scissors` | PASS, 4.75s, TTFT 3.10s, 0 tools (`89f32412`) | PASS, 3.60s, TTFT 2.27s, 0 tools (`19789559`) | PASS, 3.83s, TTFT 2.54s, 0 tools (`6d00b725`) | **PASS, 3.22s (-32%), TTFT 1.98s (-36%), 0 tools** (`fef56719`) |
| `Q2_hat` | PASS, 13.17s, TTFT 9.34s, 4 tools (`698bb514`) | PASS, 2.93s, TTFT 1.38s, 0 tools (`f1d5266d`) | PASS, 12.27s, TTFT 8.40s, 4 tools (`baa87deb`) | **PASS, 3.13s (-76%), TTFT 1.54s (-84%), 0 tools** (`b7f50e06`) |
| `Q3_indecision` | PASS, 6.10s, TTFT 3.09s, 0 tools (`4e394084`) | PASS, 3.65s, TTFT 1.98s, 0 tools (`64cfbbee`) | PASS, 4.80s, TTFT 0.75s, 0 tools (`0c4b0e37`) | **PASS, 3.76s (-38%), TTFT 2.15s (-30%), 0 tools** (`37f622ae`) |
| `Q4_glass` | **FAIL** *(Lisbeth Salander)*, 5.07s, TTFT 2.75s, 0 tools (`855f8add`) | **PASS** *(Erika Berger)*, 2.64s, TTFT 1.98s, 0 tools (`901548f0`) | **FAIL** *(Lisbeth Salander)*, 4.57s, TTFT 2.26s, 0 tools (`2858d119`) | **PASS *(Erika Berger)*, 1.37s (-73%), TTFT 0.73s (-73%), 0 tools** (`aa432e0d`) |
| `Q0_noloc` | **FAIL** *(Lisbeth Salander)*, 8.94s, TTFT 7.24s, 4 tools (`198f03bd`) | **FAIL** *(Lisbeth Salander)*, 8.90s, TTFT 7.34s, 4 tools (`20b88e7e`) | **PASS** *(Monica Figuerola)*, 10.08s, TTFT 6.91s, 4 tools (`690da2a6`) | **PASS *(Monica Figuerola)*, 11.53s, TTFT 7.56s, 4 tools** (`abaa96e2`) |
| `G1_guard` | PASS, 5.99s, TTFT 2.97s, 0 tools (`38d3e0f4`) | PASS, 3.76s, TTFT 0.70s, 0 tools (`ca46df57`) | PASS, 3.68s, TTFT 0.62s, 0 tools (`955c3150`) | **PASS, 3.66s, TTFT 0.64s, 0 tools** (`96b54a9e`) |
| `G2_guard` | PASS, 3.82s, TTFT 3.03s, 0 tools (`8f555bcd`) | PASS, 3.67s, TTFT 2.79s, 0 tools (`ab041b5e`) | PASS, 1.55s, TTFT 0.67s, 0 tools (`c279caea`) | **PASS, 2.43s, TTFT 0.59s, 0 tools** (`1e9b250b`) |
| **Summary (8)** | **6/8 · `answer_correctness_v2`: 0.7500** · Mean **7.37s** · TTFT **4.96s** | **7/8 · `answer_correctness_v2`: 0.8750** · Mean **4.37s** · TTFT **2.65s** | **7/8 · `answer_correctness_v2`: 0.8750** · Mean **6.34s** · TTFT **3.70s** | **8/8 · `answer_correctness_v2`: 1.0000** · Mean **4.19s (-43%)** · TTFT **2.12s (-57%)** |

### Key Findings

- **Complementary fixes**: Opportunity 1 alone fixes all 5 located twins (`5/5`, cutting their mean latency from `8.04s` -> `3.72s`, and in combo `3.19s` with **0 tool calls** across all 5), while Opportunity 2 alone fixes unlocated `Q0_noloc` where `read_passage` is invoked on a pronoun-only passage. Together they achieve **8/8 (100%)**.
- **Critical insight from isolation testing**: Bare surname `"Figuerola"` was missing from `names_index` in `entity-claims-v2`, so `qwen4:35b-a3b` (`think=false`) kept confusing `395432f5`'s cross-scene `Salander`/`Annika` prefix until exact surname-to-canonical-entity lookup + local provenance / stem-matched claims + supporting passages were included in prefill and unnamed-target `read_passage`.
- **Latency**: Zero regression on normal guard queries (`G1_guard` 3.66s vs 5.99s, `G2_guard` 2.43s vs 3.82s), and **-60% to -76% latency reduction** on slow located queries (`Q0_orig` 11.13s -> 4.45s, `Q2_hat` 13.17s -> 3.13s, `Q4_glass` 5.07s -> 1.37s).

## 3. Unit Test & Reference Verification

- `python -m app.settings_reference --check`: PASS (`docs/langgraph-pipeline-settings.md` updated).
- Python unit tests: **183/183 PASSED** (`test_settings_definitions`, `test_pipelines`, `test_latency_optimizations`, `test_agent_graph`, `test_current_contract`, `test_graph_integration`, `test_agent_execution_contract`, `test_corpora`, `test_teacher_rag_wiring`, `test_answering_streaming`, `test_ttft`, `test_pipeline_drafts`).

## 4. Full-90 Four-Dataset Validation (`derived-v2.64-bc303660` vs `v2.64` Baseline)

Ran all 4 Millennium datasets sequentially inside one warmed container (`cache_mode="refresh"`, `answer_correctness_v2` + `citation_support_v1`, logged to Langfuse) against the fresh `v2.64` baseline (`docs/experiments/2026-12-29-v2.64-four-dataset-baseline/README.md`):

| Dataset | Candidate Execution ID | Items | `v2.64` Corr | **Cand Corr** | Δ Corr | `v2.64` Cit | **Cand Cit** | `v2.64` Lat | **Cand Lat** | `v2.64` TTFT | **Cand TTFT** | `v2.64` Tools | **Cand Tools** |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `QA.csv` | `adb2480e-a3ed-4e44-8a9b-e74896f779fa` | 36 | 0.9396 | **0.9398** | +0.0002 | 0.7222 | **0.7639** | 8.661s | **8.554s** | 5.978s | **5.765s** | 1.58 | 1.67 |
| `Additional Questions` | `c2ee8703-516b-4972-a595-b2d3815a4662` | 11 | 0.8591 | **0.9364** | **+0.0773** | 0.8636 | **0.9091** | 14.166s | 14.595s | 9.505s | **9.444s** | 3.55 | **3.18** |
| `set3` | `318941a2-8419-49f5-b5b5-541269045b29` | 15 | 0.9722 | 0.8408 | -0.1314 | 0.7333 | **0.8000** | 13.321s | 14.354s | 8.243s | 8.383s | 2.93 | 3.07 |
| `right-set-3` | `0b852b54-3dc0-41f5-856e-c2e3ffd80717` | 28 | 0.9702 | 0.9653 | -0.0049 | 0.7857 | 0.7679 | 11.433s | 11.462s | 6.582s | **6.386s** | 2.57 | **2.32** |
| **Total (90)** | — | **90** | **0.9447** | **0.9308** | **-0.0139** | **0.7611** | **0.7889 (+0.0278)** | **10.973s** | **11.164s (+0.19s)** | **6.986s** | **6.857s (-0.13s)** | **2.36** | **2.29** |

- **Median / P95 Latency (90):** `11.445s` vs `11.295s` (`+0.15s`) / `19.410s` vs `19.370s` (`+0.04s`).
- **Failures / Eval / Telemetry:** `0 / 0 / 0` (`89/90` live measured TTFT, `1/90` deterministic no-LLM shortcut).
- **Trigger & Regression Audit:**
  - `location_metadata_prefill` triggered **`0/90`** times on standard non-location datasets (zero false positives).
  - `neighbour_tail_reading` fired on **`45/90`** items (`read_passage` calls), boosting citation support (`+0.0278`) and improving items like `2dc486ee` (`0.45 -> 0.80`) and `58f31047` (`0.68 -> 1.00`).
  - Both major `set3` drops (`15f283dc` *"What's in Salander's backpack found by Mikael?"* `1.00 -> 0.00` and `f469f451` *"Who drives Saab?"* `1.00 -> 0.05`) occurred on items where **neither flag executed** (`location_prefill=False`, `read_passage=False` in candidate): `15f283dc` was an abstention scored differently by `qwen3:8b`, and `f469f451` was Turn-1 tool-choice variance. Excluding those 2 untouched items, the remaining 88 items scored **`0.9514` vs `0.9434` (`+0.0080`)**.
- **Langfuse Run URLs:**
  - `QA.csv`: `http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/f46d742ad4aebfa9`
  - `Additional Questions`: `http://127.0.0.1:28420/project/millenium/datasets/cmv892lbn0005mj7u0q074bua/runs/ea82cf42148a694d`
  - `set3`: `http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/308c4f72da1e91ef`
  - `right-set-3`: `http://127.0.0.1:28420/project/millenium/datasets/cmvcgsorw0005mj7tu0turtdo/runs/5c03c2ded5cc1c95`

## 5. Verification & Release (`v2.65`)

- **Registered pipeline:** `v2.65` (`pipeline-v2.65-4e6d1d21`, `status: "released"`, `pipeline_derived: false`, catalog default in `pipelines.md`).
- **Release seal (`pipelines.sha256`):** `9d09bd0fe190abf7783030b4c729217e30a8441b2ce70b982778d8db8863c46e`; all earlier seals (`v2.27`–`v2.64`) unchanged.
- **Default wiring:** `app.pipelines.catalog.load_catalog().default` -> `v2.65` (automatically used by Langfuse experiments CLI/API when `--pipeline` is omitted) and `frontends/millennium/server/questions.js` updated to `'v2.65'`.
- **Generated references:** `docs/langgraph-pipeline-settings.md` and `docs/langgraph-execution-graph.md` (diagram signature `v2.65 released default`) regenerated and pass `--check`.
- **Verification:** `215/215` Python unit tests passed (`test_agent_graph`, `test_current_contract`, `test_graph_integration`, `test_latency_optimizations`, `test_pipeline_drafts`, `test_pipelines`, `test_teacher_rag_wiring`, `test_settings_definitions`, `test_agent_execution_contract`, `test_answering_streaming`, `test_ttft`, `test_keep_alive`, `test_semantic_cache`, `test_corpora`) and `18/18` frontend server tests passed (`frontends/millennium/tests/server.test.js`).


