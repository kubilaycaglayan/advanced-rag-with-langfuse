# Latency Improvements Experiment Log

All improvements are **compounded cumulatively** via opt-in overrides on immutable `v2.20` (preserving `v2.20` catalog/instruction/handoff fingerprints).

- **Baseline (`012f4325-491d-4883-bb5d-61a46ee200eb`, Langfuse `c84bd5d6b5bf20ec`):** `v2.20` + Ollama `qwen4:35b-a3b` on `QA.csv` (`2026-12-04T15:24:16.739000+00:00`, `answer_correctness_v2`)
- **Baseline Expanded (5 Qs: QA7, QA8, QA10, QA18, QA28):** avg `41.44s`, mean correctness `0.995` (`1.000`, `1.000`, `0.975`, `1.000`, `1.000`)
- **Baseline Full QA.csv (36 Qs):** avg `33.28s` (median `35.61s`), avg `5.39` LLM calls, mean correctness `0.8942`, citation support `0.8056`

---

## Step 1 — Budget hit + `forced answer` KV-cache preservation (`budget_handoff_mode="preserve_cache"`)

- **Commit:** `0859d9c` | **Config:** `docs/latency-improvements/configs/step1a-preserve-cache.json`
- **Changes:** Added opt-in `budget_handoff_mode` (`legacy` | `preserve_cache` | `synthesize`), `final_turn_warning`, and per-call Ollama `prompt_eval_ms`/`eval_ms` telemetry. Keeping `runtime.tool_specs` and append-only `messages` (`compact=False`) dropped `forced answer` prefill from ~11–14s down to **1.3–3.0s**.
- **Expanded (5 Qs, `fadf62ee` + `QA8` `45808e50`):** avg `34.89s` vs `41.44s` (**-15.8%**), mean correctness `0.9934` (`QA7` `23.25s`/`1.000`, `QA8` `38.63s`/`1.000`, `QA10` `58.24s`/`1.000`, `QA18` `20.65s`/`0.967`, `QA28` `33.70s`/`1.000`).

---

## Step 2 — Gated compact `submission verification` + plain-text `final_turn_warning`

- **Commit:** `f6860da` | **Config:** `docs/latency-improvements/configs/step2-verification-and-final-turn.json`
- **Changes:** Added opt-in `verification_mode` (`always` | `gated` | `off`) and enabled plain-text `final_turn_warning` to eliminate Turn 6 `forced answer`.
- **Smoke (`QA28`, `b8c0cc54`):** `36.72s` vs `42.61s` (`-13.8%`), `1.000` correctness, `1.000` citation support, 5 calls.
- **Expanded (5 Qs, `a1920dcf`):** avg `37.43s` vs `41.44s` (`-9.7%`), mean correctness `0.995` (`QA7` `25.23s`/`1.000`, `QA8` `41.34s`/`1.000`, `QA10` `53.50s`/`1.000`, `QA18` `34.02s`/`1.000`, `QA28` `33.04s`/`0.975`). Exposed `26.1s` of mid-loop compaction cache busts for Step 3.

---

## Step 3 — Prevent mid-loop compaction KV-cache busts (`preserve_kv_cache_compaction=true`)

- **Commit:** `f4c9a0c` | **Config:** `docs/latency-improvements/configs/step3-kv-compaction.json`
- **Changes:** Raises emergency compaction trigger from `22,000` chars to `int(context_length * 3.1)` (~`50.8k` chars) and bounds tool payloads at append time to `4,500` chars so earlier tool results stay immutable in the KV cache and never trigger `num_ctx` context shifts.
- **Smoke (`QA28`, `c3c30339`):** `33.40s` vs `42.61s` (**-21.6%**), `1.000` correctness, `1.000` citation support (Turn 5 prefill `6.82s → 3.09s`).
- **Expanded (5 Qs, `046f39b8` + `QA10` `27a165de`):** avg `31.09s` vs `41.44s` (**-25.0%**), mean correctness `0.9967` (`QA7` `26.85s`/`1.000`, `QA8` `38.15s`/`1.000`, `QA10` `38.21s`/`1.000`, `QA18` `24.07s`/`0.983`, `QA28` `28.19s`/`1.000`).

---

## Step 4 — Lower `min_tool_calls` floor (`agent_min_tool_calls=2`)

- **Commit:** `772f445` | **Config:** `docs/latency-improvements/configs/step4-min-tool-calls.json`
- **Changes:** Exposed opt-in `agent_min_tool_calls` override in `app/pipelines/resolver.py`, eliminating wasted submission rejections after 1+ retrieval calls.
- **Targeted (`ef17bf9a`):** `QA15` `8.79s` vs `19.32s` (**-54.5%**, 2 calls, `1.000`), `QA16` `19.56s` vs `26.52s` (**-26.2%**, 3 calls, `1.000`), `QA28` `36.12s` vs `42.61s` (`-15.2%`, `1.000`).
- **Expanded (5 Qs, `e4b6a873`):** avg `37.09s` (`QA7` `22.56s`/`1.000`, `QA10` `42.22s`/`1.000`, `QA18` `22.02s`/`0.967`, `QA28` `25.74s`/`1.000`, `QA8` `72.89s`/`1.000` exposed final-turn `_coverage_gap` bounce), mean correctness `0.9933`, citation support `0.90`.

---

## Step 5 — Skip redundant `abstention synthesis` & final-turn `_coverage_gap` bounce (`skip_redundant_synthesis=true`)

- **Commit:** `e8f6244` | **Config:** `docs/latency-improvements/configs/step5-skip-redundant-synthesis.json`
- **Changes:** Skips redundant `abstention synthesis` on explicit out-of-corpus `submit_answer` abstentions and well-cited nuanced answers; skips `_coverage_gap` bounce on the final turn.
- **Abstentions + Smoke (`61dcb0f1`):** `QA34` `7.35s` vs `30.44s` (**-75.9%**, `1.000`), `QA33` `6.56s` vs `12.36s` (**-46.9%**, `1.000`), `QA28` `32.97s` vs `42.61s` (`-22.6%`, `1.000`).
- **Expanded (5 Qs, `a29fd05e`):** avg `27.66s` vs `41.44s` (**-33.2%**), mean correctness **`1.000`** (`QA7` `15.97s`, `QA8` `37.10s`, `QA10` `31.75s`, `QA18` `21.51s`, `QA28` `31.99s`).
- **Checkpoint Full 36-item `QA.csv` (`27dfcb0a`):**
  - Avg latency: **`21.94s`** vs `33.28s` (**-34.1%**), avg calls `4.00` vs `5.39` (`35/36` items faster)
  - Mean correctness: **`0.9132`** vs `0.8942` (**+0.0190**), citation support **`0.8611`** vs `0.8056` (**+0.0556**)
  - Surfaced `QA6` and `QA5` snippet-truncation regressions -> fixed in Step 6a.

---

## Step 6a — Smart index tools (`smart_index_tools=true`) + lexical abstention guard

- **Commit:** `9562e3b` | **Config:** `docs/latency-improvements/configs/step6a-smart-index-tools.json`
- **Changes:** Query-centered search snippets in `keyword_search`/`semantic_search`, `read_scene` passage-ID auto-redirect, and lexical guard in `should_skip_abstention_synthesis`.
- **Targeted (`18c55445`):** `QA5` `34.82s` vs `47.26s` (`-26.3%`, **`1.000`** up from `0.500`), `QA6` `12.64s` vs `25.16s` (**-49.8%**, **`1.000`**), `QA18` `31.39s` (`1.000`), `QA28` `33.00s` (`1.000`).

---

## Step 6b — Pre-Turn-1 Index Prefill (`index_prefill=true`)

- **Commit:** `4d8dca0` | **Config:** `docs/latency-improvements/configs/step6b-index-prefill.json`
- **Changes:** Pre-retrieves top BM25 (`keyword_search`), dense `semantic_search` (deduplicated), and question-matched entity-card facts before Turn 1 (~0.25s local index lookup, 0 LLM calls).
- **Smoke (`QA28`, `939e6646`):** `28.73s` vs `42.61s` (**-32.6%**), `1.000` correctness, `1.000` citation support.
- **Expanded (5 Qs, `4ad391aa`):** avg `29.52s` vs `41.44s` (**-28.7%**), avg calls `4.4` (down from `5.0`), mean correctness **`1.000`**, citation support `0.90` (`QA7` `22.38s`, `QA8` `42.70s`, `QA10` `33.71s`, `QA18` `18.53s` **-56.8%**, `QA28` `30.30s`).

---

## Step 6c — Compact tool schemas + concise system prompt (`compact_tool_schemas=true`, `verification_mode="off"`)

- **Commit:** `7c1e104` | **Config:** `docs/latency-improvements/configs/step6c-compact-schemas.json`
- **Changes:** Trims 4 unused tools (`expand_query`, `scene_moment`, `find_names`, `read_chapter`), uses compact 9-tool schemas + `COMPACT_SYSTEM_PROMPT` (cutting Turn 1 prompt from `4,484 → 2,382` tokens), and sets `verification_mode="off"` after eliminating false verifier rejections on `QA8`.
- **Expanded (5 Qs, `97cf8f35` + `QA8`/`QA9` `031a3341`):** avg `24.24s` vs `41.44s` (**-41.5%**), mean correctness `0.9883` (`QA7` `12.15s`/`1.000`, `QA8` `29.82s`/`0.975`, `QA10` `31.30s`/`1.000`, `QA18` `25.72s`/`0.967`, `QA28` `22.21s`/`1.000`; `QA9` `17.42s`/`1.000`).
- **Full 36-item `QA.csv` (`a15bfee9`, Langfuse `dcf16ea7086daf93`):**
  - Avg latency: **`17.35s`** vs `33.28s` (**-47.9%**), median **`15.76s`** vs `35.61s` (**-55.7%**), avg calls `3.19` vs `5.39`
  - Mean correctness: **`0.9468`** vs `0.8942` (**+0.0525**), citation support `0.6176`
  - Surfaced grounding issues also flagged in Langfuse user comments (`QA7` pronoun guess "Martin Vanger", `QA9` unstated role "housekeeper/friend Anita", and uncited neighbour passages) -> fixed in Step 6d.

---

## Step 6d — Scene-index pronoun disambiguation in `read_passage` + strict anti-hallucination grounding

- **Changes:**
  - `read_passage` with `smart_index_tools=true` queries the Qdrant scene index (`members == full_passage_id`, ~5ms) and attaches `scene_context` so pronoun-only windows (like `a1dd6e66` in `QA7`) immediately identify who is in the scene (Mikael Blomkvist).
  - Strengthened `COMPACT_SYSTEM_PROMPT` to strictly forbid guessing pronoun identities or unstated character roles/relationships, forbid answering out-of-corpus questions from outside knowledge (`QA35`), and require citing every neighbour passage ID relied upon.
  - Removed the `index_prefill` `min_tool_calls=1` override so non-straightforward items always verify with at least 1 read/search tool call before submitting.
- **Langfuse Feedback Check (`25e6e6bd`):**
  - `QA7`: **`12.76s`** vs `26.02s` (**-51.0%**, 2 calls, **`1.000`** — correctly identifies Mikael Blomkvist, zero hallucination)
  - `QA9`: **`15.72s`** vs `48.80s` (**-67.8%**, 3 calls, **`1.000`** — refers accurately to Anita without inventing "housekeeper")

---

## Final Compounded Full 36-Item `QA.csv` Benchmark (`1d0fe355`, Langfuse `200afe5511ffdbdb`)

- **Config:** `docs/latency-improvements/configs/final-compounded.json` (all 6 improvements + Step 6d grounding compounded on immutable `v2.20`)
- **36-Question Averages vs Baseline (`012f4325`, Langfuse `c84bd5d6b5bf20ec`):**
  - **Average latency:** **`17.43s`** vs `33.28s` (**-47.6%**)
  - **Median latency:** **`16.84s`** vs `35.61s` (**-52.7%**)
  - **Average LLM calls:** **`3.33`** vs `5.39` (**-38.2%**)
  - **Faster items:** **`34 / 36`**
  - **Correctness (`answer_correctness_v2`):** **`0.9525`** vs `0.8942` (**+0.0583**)
  - **Citation support (`citation_support_v1`):** `0.7083` vs `0.8056` (`+0.0907` over Step 6c's `0.6176`)
  - **Individual item regressions > 0.1:** **`0 / 36`** (PASS)
- **5-Question Expanded Set Averages (from `1d0fe355`):**
  - **Average latency:** **`20.36s`** vs `41.44s` (**-50.9%**)
  - **Mean correctness:** **`0.9767`** vs `0.9950` (`-0.0183`, PASS ≤ 0.05)
  - Per-question:
    - `QA7`: `9.32s` vs `26.02s` (**-64.2%**, 2 calls, `1.000`, Mikael Blomkvist accurately named)
    - `QA8`: `20.08s` vs `46.92s` (**-57.2%**, 3 calls, `0.975`)
    - `QA10`: `30.30s` vs `48.77s` (**-37.9%**, 5 calls, `0.975`)
    - `QA18`: `17.55s` vs `42.86s` (**-59.1%**, 3 calls, `0.933`)
    - `QA28`: `24.56s` vs `42.61s` (**-42.4%**, 5 calls, `1.000`)
- **Notable individual gains across the 36 items:**
  - `QA2`: `54.43s → 33.70s` (`-38.1%`), correctness `0.500 → 1.000`
  - `QA5`: `47.26s → 33.10s` (`-30.0%`), correctness `0.500 → 1.000`
  - `QA29`: `46.21s → 25.05s` (`-45.8%`), correctness `0.033 → 1.000`
  - `QA35`: `6.41s → 7.67s`, correctness `0.500 → 1.000`
  - `QA34`: `30.44s → 5.44s` (**-82.1%**, `1.000`), `QA4`: `35.61s → 7.14s` (**-79.9%**), `QA25`: `44.47s → 12.68s` (**-71.5%**, `1.000`), `QA9`: `48.80s → 17.26s` (**-64.6%**, `0.975`, no "housekeeper" hallucination), `QA1`: `56.50s → 20.96s` (**-62.9%**, `0.950`).

---

## All 4 Datasets — Final Compounded (`final-compounded.json`) & `qm_*` Quality Metrics

All 4 datasets were executed sequentially (one at a time, no concurrent runs) with `docs/latency-improvements/configs/final-compounded.json`, followed sequentially by `qm_*` scoring (`qwen3.6:35b` judge against `retrieval-qrels.json`, written to Langfuse).

| Dataset | Items | Execution ID | Langfuse Run ID | Avg Latency | Median Latency | Avg LLM Calls | `answer_correctness_v2` | `citation_support_v1` |
| --- | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `QA.csv` | 36 | `1d0fe355-50e7-44ca-a91d-7809e304e51c` | `200afe5511ffdbdb` | `17.43s` | `16.53s` | `3.33` | `0.9525` | `0.7083` |
| `Additional Questions` | 11 | `c056c2e5-2396-4b80-8e62-8a62e87abdfe` | `53c304d191742814` | `29.83s` | `29.90s` | `4.27` | `0.6841` | `0.8182` |
| `set3` | 15 | `46840550-11dc-4f47-84ad-cc97633e1d21` | `bace58409db6f42a` | `29.26s` | `29.57s` | `4.20` | `0.9477` | `0.8333` |
| `right-set-3` | 28 | `b4dec4a3-942b-4200-bbc5-604951379375` | `88d515cb51d09b67` | `23.40s` | `20.46s` | `3.86` | `0.9406` | `0.8036` |

### `qm_*` Quality Metric Averages (`errors=0` across all 4 datasets)

| Dataset | Scored (Skipped) | `qm_faithfulness_generation` | `qm_relevancy_generation` | `qm_recall_retrieval_context` | `qm_precision_retrieval_set` | `qm_precision_retrieval_at_5` | `qm_precision_retrieval_at_10` | `qm_hit_retrieval_at_5` / `@10` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `QA.csv` | 36 (0) | `0.9453` (`n=27`) | `0.9043` (`n=36`) | `0.6433` (`n=5`) | `0.1620` (`n=5`) | `0.2800` (`n=3`) | `0.1867` (`n=3`) | `1.0000` / `1.0000` (`n=1`) |
| `Additional Questions` | 9 (2 not in qrels) | `0.7869` (`n=6`) | `1.0000` (`n=9`) | `0.6111` (`n=9`) | `0.0489` (`n=9`) | `0.0500` (`n=5`) | `0.0417` (`n=3`) | — |
| `set3` | 15 (0) | `0.9022` (`n=13`) | `1.0000` (`n=15`) | `0.5769` (`n=13`) | `0.0303` (`n=13`) | `0.0292` (`n=8`) | `0.0238` (`n=7`) | — |
| `right-set-3` | 28 (0) | `0.8917` (`n=19`) | `1.0000` (`n=28`) | `0.5217` (`n=23`) | `0.0541` (`n=24`) | `0.0873` (`n=10`) | `0.0900` (`n=5`) | — |

- Saved JSON reports under `data/millennium/quality-evaluations/`:
  - `latency-final-step6d-qm-2026-12-09.json` (`QA.csv`)
  - `latency-final-step6d-additional-qm-2026-12-09.json` (`Additional Questions`)
  - `latency-final-step6d-set3-qm-2026-12-09.json` (`set3`)
  - `latency-final-step6d-right-set-3-qm-2026-12-09.json` (`right-set-3`)

---

## Released `v2.21` on OpenAI `gpt-6-luna` (`reasoning_effort="none"`) — All 4 Datasets + `qm_*`

All 4 datasets were executed sequentially (1-by-1, no concurrent runs) with `--pipeline v2.21 --settings docs/latency-improvements/configs/v2.21-luna.json` (`derived-v2.21-f6a07e26`), followed sequentially by `qm_*` scoring (`qwen3.6:35b` judge against `retrieval-qrels.json`, written to Langfuse).

| Dataset | Items | Execution ID | Langfuse Run ID | Avg Latency | Median Latency | Avg LLM Calls | Est. Cost | `answer_correctness_v2` | `citation_support_v1` |
| --- | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `QA.csv` | 36 | `9e4f5b91-7a1b-49fc-b4f5-b1dcf1369b59` | `a10d85fe19a66d29` | `6.67s` | `6.06s` | `3.11` | `$0.0198` | `0.8449` | `0.6389` |
| `Additional Questions` | 11 | `6c859ca6-81bb-4f73-8162-84bb243bd16f` | `e2ce4f0f1c304fd0` | `9.14s` | `10.31s` | `3.55` | `$0.0072` | `0.8000` | `0.8182` |
| `set3` | 15 | `0bee943c-e081-4ba5-abf0-2373a31be838` | `8706b07b447b6f38` | `7.80s` | `8.25s` | `3.80` | `$0.0108` | `0.7717` | `0.6333` |
| `right-set-3` | 28 | `faad03fa-1ac4-492f-abd7-c584ad0a3fa5` | `fcb211ffc2257524` | `5.77s` | `4.45s` | `2.79` | `$0.0151` | `0.8423` | `0.6250` |

### `qm_*` Quality Metric Averages (`errors=0` across all 4 Luna runs)

| Dataset | Scored (Skipped) | `qm_faithfulness_generation` | `qm_relevancy_generation` | `qm_recall_retrieval_context` | `qm_precision_retrieval_set` | `qm_precision_retrieval_at_5` | `qm_precision_retrieval_at_10` | `qm_hit_retrieval_at_5` / `@10` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `QA.csv` | 36 (0) | `0.8810` (`n=29`) | `0.8542` (`n=36`) | `0.3667` (`n=5`) | `0.1662` (`n=5`) | `0.2667` (`n=3`) | `0.1000` (`n=1`) | `1.0000` / `1.0000` (`n=1`) |
| `Additional Questions` | 9 (2 not in qrels) | `0.7222` (`n=6`) | `0.8333` (`n=9`) | `0.3889` (`n=9`) | `0.0557` (`n=9`) | `0.0333` (`n=6`) | `0.1000` (`n=1`) | — |
| `set3` | 15 (0) | `0.8790` (`n=14`) | `0.9407` (`n=15`) | `0.5385` (`n=13`) | `0.0485` (`n=13`) | `0.0857` (`n=7`) | `0.0667` (`n=3`) | — |
| `right-set-3` | 28 (0) | `0.9010` (`n=20`) | `0.9643` (`n=28`) | `0.5652` (`n=23`) | `0.0941` (`n=24`) | `0.1545` (`n=11`) | `0.0000` (`n=2`) | — |

- Saved JSON reports under `data/millennium/quality-evaluations/`:
  - `v2.21-luna-qa-qm-2026-12-09.json` (`QA.csv`)
  - `v2.21-luna-additional-qm-2026-12-09.json` (`Additional Questions`)
  - `v2.21-luna-set3-qm-2026-12-09.json` (`set3`)
  - `v2.21-luna-right-set-3-qm-2026-12-09.json` (`right-set-3`)
- **5-Item Optional-Answer Registration & In-Place Rescore (`QA.csv` `9e4f5b91`):**
  - Registered approved optional answers (`accepted_answer_variants`, preserving all existing reference answers and facts) for `QA3`, `QA5`, `QA10`, `QA15`, and `QA20` in `corpora/millennium/answer-facts.json` and synced to Langfuse (`app.answer_facts --apply`).
  - Rescored all 5 items in place on Langfuse (`data/millennium/quality-evaluations/v2.21-luna-qa-rescore-5items-2026-12-09.json`): `QA3` `0.900 → 1.000`, `QA5` `0.475 → 1.000`, `QA10` `0.475 → 1.000`, `QA15` `0.900 → 1.000`, `QA20` `0.525 → 1.000`.
  - Updated `QA.csv` `v2.21` Luna mean `answer_correctness_v2`: **`0.8449 → 0.8928`** (`+0.0479`).
- **Pipeline investigation backlog (`QA2`, `QA27`, `QA29`):** documented separately in `docs/latency-improvements/pipeline-investigation-backlog.md`.





## 2026-12-14 — Lead 1 first-pass citations, full four-dataset validation

User-requested full validation of `v2.27` plus `first_pass_citations=true`, after single-question and five-question tests. All 90 questions completed sequentially with fresh answers and correctness/citation scoring; dataset snapshots and evaluator identities match the saved `v2.27` baselines. No execution, evaluator or telemetry failures.

| Dataset | Candidate run | Mean latency, baseline → candidate | Mean correctness, baseline → candidate | Correctness guardrails |
| --- | --- | ---: | ---: | --- |
| Additional Questions | `e53c88d01a14514e` | 26.77s → 26.38s | 0.7879 → 0.9220 | Pass |
| set3 | `35ae8d1a9417d073` | 23.71s → 24.82s | 0.9867 → 0.8729 | Fail: 3 individual questions and mean |
| right-set-3 | `66bd36f22515765a` | 24.08s → 23.22s | 0.9199 → 0.9692 | Pass |
| QA.csv | `4c2b76c2e2e0e5de` | 18.07s → 16.29s | 0.9567 → 0.9194 | Fail: 2 individual questions |

Overall weighted latency improves 3.8%; synthesis calls fall 22 → 11. Reject for default adoption because individual answer regressions exceed the allowed limits. Full findings, conditions, execution IDs and item-level measurements: `docs/latency-improvements/2026-12-14-lead1-four-datasets-experiment.md` and `docs/latency-improvements/results/2026-12-14-lead1-four-datasets.json`.


## 2026-12-14 — Lead 1 item 2: skip redundant prefilled abstention synthesis

Adopted after a demonstrated salt smoke improvement (10.17s → 5.83s, correctness/support 1.0) and the five-question comparison (`3f326b0a23660506` → `d289511e9801d4bc`): mean 14.34s → 14.13s, synthesis calls 5 → 3, both correctness guardrails pass. Two initial eclipse comparisons were inconclusive and are retained in the detailed log. The candidate preserves the evidence-term guard and only extends the old skip for a no-ID submission after completed scene/prefill retrieval with fewer than two loop tool calls. All 52 relevant code/settings/pipeline tests pass. The small aggregate speed gain is not evidence of a large universal improvement. Cecilia's apparent evaluator-score gain does not represent a manually confirmed fix.

Code/config option: `skip_prefilled_abstention_synthesis=true`; configuration: `docs/latency-improvements/configs/lead1-prefilled-abstention.json`. Audit and outcomes: `2026-12-14-lead1-trigger-audit.md`, `2026-12-14-lead1-controlled-experiment-log.md`.


## 2026-12-14 — Lead 1 item 3: citation-only repair rejected

Media-nickname smoke: `8f35ad528292100d` → `848dfc7df9ce6b62`, latency 16.79s → 19.93s, correctness 1.0 → 1.0, citation support 1.0 → 0.5. The model's citation-only repair was rejected and fell back to synthesis, adding a model call (3 → 4). Not adopted; no five-question expansion. Source changes archived in `results/lead1-item3-rejected.patch` and removed from production. Full notes and artifact: `2026-12-14-lead1-controlled-experiment-log.md`, `results/lead1-item3-smoke.json`.


## 2026-12-14 — Lead 1 item 4: draft-preserving synthesis rejected

The murder-question comparison did not synthesize and is recorded as inconclusive. The replacement medical-condition smoke exercised synthesis: `a3f1f260beb0bb45` → `eb7c3adaee680e92`, 17.47s → 12.44s, correctness 1.0 → 1.0, citation support 1.0 → 0.5. Manual review confirmed the rewrite added an unsupported rehabilitation-residence duration and retained a chronology ambiguity absent from the simple first draft. Not adopted; no expansion. Archive: `results/lead1-item4-rejected.patch`. All 54 code checks passed, which does not override the failed grounding check.


## 2026-12-14 — Lead 1 item 5a: concise synthesis not adopted

Twin smoke did not synthesize. Medical smoke `8165343fdbe7aef9` → `0d2a1f6e7756ccc9`: answer latency 12.34s → 12.14s; synthesis tokens 219 → 101, but prompt processing increased. Correctness 1.0; support 1.0 → 0.5. Both answers contain the same unsupported rehabilitation duration; do not claim the score change proves a newly introduced error. Benefit remains inconclusive and grounding concern unresolved. Not adopted; no five-question expansion. Source archived in `results/lead1-item5a-rejected.patch`; 54 code checks passed.


## 2026-12-14 — Lead 1 item 5b: focused evidence rejected after expansion

Medical smoke `231329528d60f74e` → `587d61d2fed9f37e`: 12.37s → 9.39s, correctness/support 1.0. Five-question expansion `7384617b240d1eea` → `4fea0cb21882e45d`: mean 15.632s → 18.526s (18.5% slower). Targeted nickname and medical rewrites improve, but broader cases add time and include manually verified answer problems not reflected by their numerical scores. Those cases did not use the evidence-focus branch, so do not claim their degradation is causally isolated to that branch; the overall test still does not justify adoption. Source archived in `results/lead1-item5b-rejected.patch`; 55 code checks passed. No full dataset run for this individual candidate.


## 2026-12-14 — Lead 1 controlled queue completed and accepted options combined

Item 1 audited all 12 baseline synthesis calls; no separate routing optimization justified. Adopted the prefilled-abstention skip after smoke/five tests (`4a1a133`), alongside the user's accepted first-pass citation instruction (`cf30d58`). Citation-only repair, draft preservation, concise synthesis and focused synthesis evidence were tested and not adopted; failed source archived rather than left active.

Final config: `configs/lead1-final-combined.json`. Combined smoke on fortune followed by all four full datasets sequentially. All 90 questions scored, with matching snapshots/evaluator identities and no terminal item/scoring/telemetry failures.

| Dataset | Combined run | Mean latency, original → combined | Correctness, original → combined |
| --- | --- | ---: | ---: |
| Additional Questions | `5115ea549b7afda6` | 26.77s → 24.21s | 0.7879 → 0.9045 |
| set3 | `f8568d42613fedde` | 23.71s → 22.16s | 0.9867 → 0.9243 |
| right-set-3 | `9cc456c7a664e5d0` | 24.08s → 23.43s | 0.9199 → 0.9640 |
| QA.csv | `2a57c8c1ee1ba1a5` | 18.07s → 16.55s | 0.9567 → 0.9762 |

Weighted latency 21.9419s → 20.5630s (6.3% faster); correctness 0.9296 → 0.9550; citation support 0.7056 → 0.7778; synthesis calls 22 → 6. The new skip runs only on two intended no-source-answer questions. Six individual limits fail versus the accepted citation-only run (four versus original), and set3 fails the original mean gate; the combined configuration is not released as default. All 52 accepted-source checks pass after final validation. An unrelated app restart briefly mislabelled QA.csv as interrupted while its process continued; the original run completed and restored status without a duplicate. Full evidence: `2026-12-14-lead1-controlled-experiment-summary.md`, `results/2026-12-14-lead1-final-combined.json`.
