# Latency Improvements Experiment Log

- **Baseline:** `v2.20` + `{"agent_provider": "ollama", "agent_model": "qwen4:35b-a3b"}` (`012f4325-491d-4883-bb5d-61a46ee200eb`, `QA.csv` version `2026-12-04T15:24:16.739000+00:00`, `answer_correctness_v2`)
- **Baseline Expanded (5 Qs: QA7, QA8, QA10, QA18, QA28):** `207.18s` total (`41.44s` avg), mean correctness `0.995` (`1.000`, `1.000`, `0.975`, `1.000`, `1.000`)
- **Baseline Full QA.csv (36 Qs):** `1,198s` total (`33.3s` avg), mean correctness `0.8942`

---

## Step 1 — Budget hit + `forced answer` KV-cache preservation (`budget_handoff_mode="preserve_cache"`)

- **Changes:**
  - Added opt-in `budget_handoff_mode` (`legacy` | `preserve_cache` | `synthesize`) and `final_turn_warning` in `app/settings_definitions.py`, `app/pipelines/resolver.py`, `app/agent/latency.py`, `app/agent/execution.py`, `app/agent/tools/submission.py`, `app/models/agent.py`.
  - Kept `v2.20` default behavior and instruction/handoff fingerprints 100% immutable.
  - Recorded Ollama `total_ms`, `load_ms`, `prompt_eval_ms`, `eval_ms` in `call_details` for direct KV-cache visibility.
  - Finding: `final_turn_warning` alone traded a `forced answer` for an uncached 8k-token `submission verification` call; keeping `final_turn_warning` ready to enable once Item 2 optimizes verification.
  - `budget_handoff_mode="preserve_cache"` keeps `runtime.tool_specs` and append-only `messages` (`compact=False`, `num_predict=550`) on budget exit, dropping `forced answer` prefill from ~11–14s down to **1.3–3.0s**.
- **Smoke (`QA28`, `d082f049`):** `1.000` correctness (`1.000` citation support), `forced answer` prefill `2.97s` on 15,686 tokens.
- **Expanded (5 Qs, `fadf62ee` + `QA8` recheck `45808e50`):**
  - `QA7`: `23.25s` vs `26.02s` (`1.000`)
  - `QA8`: `38.63s` vs `46.92s` (`1.000`, `forced answer` prefill `1.31s`)
  - `QA10`: `58.24s` vs `48.77s` (`1.000`, `forced answer` prefill `3.01s`; two mid-loop compaction busts added ~17s — addressed in Item 3)
  - `QA18`: `20.65s` vs `42.86s` (`0.967`, `forced answer` prefill `1.62s`)
  - `QA28`: `33.70s` vs `42.61s` (`1.000`, `forced answer` prefill `2.71s`)
  - **Total:** `174.47s` (`34.89s` avg) vs `207.18s` (`41.44s` avg) → **-32.71s (-15.8%)**
  - **Mean correctness:** `0.9934` vs `0.995` (`-0.0016`, PASS)

---

## Step 2 — Gated compact `submission verification` + plain-text `final_turn_warning`

- **Changes:**
  - Added opt-in `verification_mode` (`always` | `gated` | `off`) in `app/settings_definitions.py`, `app/pipelines/resolver.py`, `app/agent/latency.py`, `app/agent/submission.py` (keeping `v2.20` fingerprints immutable).
  - `gated` skips LLM verification on low-risk answers and abstentions, and runs a compact single-passage check (~1.6k–1.8k tokens, ~3.4–3.8s vs ~7–10s) only when `premise_evidence` is present.
  - Enabled `final_turn_warning=true` requesting direct plain-text cited answers on the final turn (avoiding `submit_answer` JSON overhead and eliminating Turn 6 `forced answer`).
  - Raised final-turn `num_predict` ceiling from `550` to `750` after `QA18` hit `550` mid-answer and fell back to `forced answer`.
- **Smoke (`QA28`, `b8c0cc54`):** `36.72s` vs `42.61s` baseline (`-5.89s`), `1.000` correctness, `1.000` citation support, 5 LLM calls (`stopped: content`).
- **Expanded (5 Qs, `a1920dcf`):**
  - `QA7`: `25.23s` vs `26.02s` (`1.000`, 5 calls, 0 verification)
  - `QA8`: `41.34s` vs `46.92s` (`1.000`, compact gated verification `3.85s`)
  - `QA10`: `53.50s` vs `48.77s` (`1.000`, 5 calls; `17.49s` spent on 2 mid-loop compaction busts -> Item 3)
  - `QA18`: `34.02s` vs `42.86s` (`1.000`, truncated at `550` -> bumped to `750`)
  - `QA28`: `33.04s` vs `42.61s` (`0.975`, 5 calls, `6.17s` Turn 5 compaction bust -> Item 3)
  - **Total:** `187.13s` (`37.43s` avg) vs `207.18s` (`41.44s` avg) → **-20.05s (-9.7%)** (and `26.1s` of compaction cache busts now exposed for Item 3)
  - **Mean correctness:** `0.995` vs `0.995` (`0.000` delta, PASS)

---

## Step 3 — Prevent mid-loop compaction KV-cache busts (`preserve_kv_cache_compaction=true`)

- **Changes:**
  - Added opt-in `preserve_kv_cache_compaction` in `app/settings_definitions.py`, `app/pipelines/resolver.py`, `app/agent/latency.py`, `app/models/agent.py`, `app/agent/execution.py` (keeping `v2.20` fingerprints immutable).
  - Raises emergency compaction trigger from `22,000` chars to `int(context_length * 3.1)` (~`50,800` chars for `16,384` ctx) so earlier tool messages stay immutable in Ollama's KV cache.
  - Bounds individual tool payloads at append time to `4,500` chars (eliminating both mid-loop compaction busts AND `num_ctx` context-shift spikes like `QA10` Turn 5 `15,900+750 > 16,384`).
- **Smoke (`QA28`, `c3c30339`):** `33.40s` vs `42.61s` baseline (`-9.21s`, `-21.6%`), `1.000` correctness, `1.000` citation support; Turn 5 prefill dropped `6.82s → 3.09s`.
- **Expanded (5 Qs, `046f39b8` + `QA10` clip=4500 `27a165de`):**
  - `QA7`: `26.85s` vs `26.02s` (`1.000`)
  - `QA8`: `38.15s` vs `46.92s` (`1.000`, `-8.77s`, Turn 5 prefill `2.25s`)
  - `QA10`: `38.21s` vs `48.77s` (`1.000`, `1.000` cit, `-10.56s`, Turn 5 prefill `3.40s` vs `13.66s`)
  - `QA18`: `24.07s` vs `42.86s` (`0.983`, `-18.79s`)
  - `QA28`: `28.19s` vs `42.61s` (`1.000`, `-14.42s`, Turn 5 prefill `1.81s`)
  - **Total:** `155.47s` (`31.09s` avg) vs `207.18s` (`41.44s` avg) → **-51.71s (-25.0%)**
  - **Mean correctness:** `0.9967` vs `0.995` (`+0.0017`, PASS)

---

## Step 4 — Lower `min_tool_calls` floor (`agent_min_tool_calls=2`)

- **Changes:**
  - Exposed opt-in `agent_min_tool_calls` override in `app/pipelines/resolver.py` (keeping `v2.20`'s default `min_tool_calls=4` immutable).
  - Setting `agent_min_tool_calls=2` requires at least 1 retrieval/read tool call plus `submit_answer`, eliminating all 6 wasted rejection turns on `QA3`, `QA15` (2x), `QA16`, `QA17`, `QA34`.
- **Smoke + Targeted (`QA15`, `QA16`, `QA28`, `ef17bf9a`):**
  - `QA15`: `8.79s` vs `19.32s` baseline (**-54.5%**, 2 calls, `1.000` correctness, `1.000` citation support)
  - `QA16`: `19.56s` vs `26.52s` baseline (**-26.2%**, 3 calls, `1.000` correctness, `1.000` citation support)
  - `QA28`: `36.12s` vs `42.61s` baseline (**-15.2%**, 5 calls, `1.000` correctness, `1.000` citation support)
- **Expanded (5 Qs, `e4b6a873`):**
  - `QA7`: `22.56s` vs `26.02s` (`1.000`, `-3.46s`)
  - `QA8`: `72.89s` vs `46.92s` (`1.000`; exposed a final-turn `_coverage_gap` bounce that triggered `+22.5s` `forced answer` context-shift + `+10.7s` `answer synthesis` -> fixed in Step 5)
  - `QA10`: `42.22s` vs `48.77s` (`1.000`, `-6.55s`)
  - `QA18`: `22.02s` vs `42.86s` (`0.967`, `-20.84s`, **-48.6%**)
  - `QA28`: `25.74s` vs `42.61s` (`1.000`, `-16.87s`, **-39.6%**)
  - **Total:** `185.43s` (`37.09s` avg) vs `207.18s` (`41.44s` avg) → **-21.75s (-10.5%)** (4 non-bounced Qs averaged `28.1s`)
  - **Mean correctness:** `0.9933` vs `0.995` (`-0.0017`, PASS), citation support `0.90`

---

## Step 5 — Skip redundant `abstention synthesis` & final-turn `_coverage_gap` bounce (`skip_redundant_synthesis=true`)

- **Changes:**
  - Added opt-in `skip_redundant_synthesis` in `app/settings_definitions.py`, `app/pipelines/resolver.py`, `app/agent/latency.py`, `app/agent/submission.py` (keeping `v2.20` fingerprints immutable).
  - Skips redundant `abstention synthesis` on explicit out-of-corpus `submit_answer` abstentions (`passage_ids=[]`, `tool_calls>=2`) and substantive well-cited answers that only tripped `_ABSTAIN` on a nuanced phrase (e.g., `QA10`).
  - Skips redundant `coverage rewrite` when confrontation + outcome are already well-cited, and skips `_coverage_gap` bouncing on the final turn when `final_turn_warning=true` (`app/agent/tools/coverage.py`).
- **Smoke + Abstentions (`QA28`, `QA33`, `QA34`, `61dcb0f1`):**
  - `QA28`: `32.97s` vs `42.61s` (`-9.64s`, `-22.6%`, `1.000` correctness, `1.000` cit)
  - `QA33`: `6.56s` vs `12.36s` (`-5.80s`, `-46.9%`, `1.000` correctness)
  - `QA34`: `7.35s` vs `30.44s` (`-23.09s`, **-75.9%**, `1.000` correctness, `1.000` cit)
- **Expanded (5 Qs, `a29fd05e`):**
  - `QA7`: `15.97s` vs `26.02s` (`-10.05s`, **-38.6%**, `1.000`)
  - `QA8`: `37.10s` vs `46.92s` (`-9.82s`, **-20.9%**, `1.000`)
  - `QA10`: `31.75s` vs `48.77s` (`-17.02s`, **-34.9%**, `1.000`)
  - `QA18`: `21.51s` vs `42.86s` (`-21.35s`, **-49.8%**, `1.000`)
  - `QA28`: `31.99s` vs `42.61s` (`-10.62s`, **-24.9%**, `1.000`)
  - **Total:** `138.32s` (`27.66s` avg) vs `207.18s` (`41.44s` avg) → **-68.86s (-33.2%)**
  - **Mean correctness:** `1.000` vs `0.995` (`+0.005`, PASS)

---

## Checkpoint — Full 36-item `QA.csv` Benchmark after Steps 1–5 (`27dfcb0a`)

- **Config:** `docs/latency-improvements/configs/step5-skip-redundant-synthesis.json`
- **Total runtime:** `790.00s` (`21.94s` avg) vs `1,198.07s` (`33.28s` avg) → **-408.07s (-34.1%)**
- **LLM calls:** `144` (`4.00` avg) vs `194` (`5.39` avg) → **-50 calls (-25.8%)**
- **Correctness (`answer_correctness_v2`):** **`0.9132`** vs `0.8942` (**+0.0190**)
- **Citation support (`citation_support_v1`):** **`0.8611`** vs `0.8056` (**+0.0556**)
- **35/36 items faster.** Two item regressions >0.1 identified for Item 6 fixes:
  - `QA6` (`1.000 → 0.000`): `keyword_search("Armageddon")` matched `a1dd6e66`, but the leading 300-char snippet cut off before the slogan `"ARMAGEDDON WAS YESTERDAY"`, and `skip_redundant_synthesis` skipped synthesis even though `a1dd6e66` contained `"armageddon"`.
  - `QA5` (`0.500 → 0.075`): missed digging-out-of-grave role of the cigarette case (leading snippet truncation + typo).

---

## Step 6a — Smart index tools (`smart_index_tools=true`) + lexical abstention guard

- **Changes:**
  - Added opt-in `smart_index_tools` in `app/settings_definitions.py`, `app/pipelines/resolver.py`, `app/agent/latency.py`, `app/agent/tools/search.py`, `app/agent/tools/scenes.py` (keeping `v2.20` fingerprints immutable).
  - **Query-centered search snippets:** `keyword_search` and `semantic_search` center the 300-char snippet window around the rarest/longest matched query term instead of blindly slicing `text[:300]`.
  - **`read_scene` passage-ID auto-redirect:** When `read_scene` is given a passage ID instead of a `scene_id`, automatically opens that passage window instead of returning an error turn.
  - **Lexical abstention guard:** `should_skip_abstention_synthesis` does not skip synthesis when collected evidence literally contains the question's core content terms (fixing `QA6` while still skipping genuine out-of-corpus questions like `QA33`/`QA34`/`QA35`).
- **Targeted + Smoke (`QA5`, `QA6`, `QA18`, `QA28`, `18c55445`):**
  - `QA5`: `34.82s` vs `47.26s` baseline (`-12.44s`, `-26.3%`), correctness **`1.000`** (up from `0.500` baseline / `0.075` Step 5!)
  - `QA6`: `12.64s` vs `25.16s` baseline (`-12.52s`, **-49.8%**), 3 calls, correctness **`1.000`** (up from `0.000` Step 5!)
  - `QA18`: `31.39s` vs `42.86s` (`-11.47s`, `1.000`)
  - `QA28`: `33.00s` vs `42.61s` (`-9.61s`, `1.000`)
  - **Mean correctness:** `1.000` (`4/4`, PASS)

---

## Step 6b — Pre-Turn-1 Index Prefill (`index_prefill=true`)

- **Changes:**
  - Added opt-in `index_prefill` in `app/settings_definitions.py`, `app/pipelines/resolver.py`, `app/agent/latency.py`, `app/agent/execution.py`, `app/agent/tools/submission.py` (keeping `v2.20` fingerprints immutable).
  - Runs fast local BM25 (`keyword_search`, top 3), dense `semantic_search` (top 3, deduplicated), and question-matched entity-card facts before Turn 1 (~0.25s total local index work, 0 LLM calls), formatted with `[id] book | chapter | <query-centered snippet>`.
  - Relaxes `min_tool_calls` to `1` when prefilled evidence is already present so straightforward questions can answer in 1–2 turns.
- **Smoke (`QA28`, `939e6646`):** `28.73s` vs `42.61s` baseline (`-13.88s`, **-32.6%**), `1.000` correctness, `1.000` citation support.
- **Expanded (5 Qs, `4ad391aa`):**
  - `QA7`: `22.38s` vs `26.02s` (`-3.64s`, 3 calls, `1.000`)
  - `QA8`: `42.70s` vs `46.92s` (`-4.22s`, 6 calls, `1.000`)
  - `QA10`: `33.71s` vs `48.77s` (`-15.06s`, 5 calls, `1.000`)
  - `QA18`: `18.53s` vs `42.86s` (`-24.33s`, **-56.8%**, 3 calls, `1.000`)
  - `QA28`: `30.30s` vs `42.61s` (`-12.31s`, **-28.9%**, 5 calls, `1.000`)
  - **Total:** `147.62s` (`29.52s` avg) vs `207.18s` (`41.44s` avg) → **-59.56s (-28.7%)**, LLM calls dropped `25 → 22` (`4.4` avg)
  - **Mean correctness:** `1.000` vs `0.995` (`+0.005`, PASS), citation support `0.90` (up from `0.70`)

---

## Step 6c — Compact tool schemas + concise system prompt (`compact_tool_schemas=true`, `verification_mode="off"`)

- **Changes:**
  - Added opt-in `compact_tool_schemas` in `app/settings_definitions.py`, `app/pipelines/resolver.py`, `app/agent/latency.py`, `app/agent/graph.py`, `app/agent/execution.py` (keeping `v2.20` and `instruction_fingerprint` 100% immutable).
  - Trims 4 unused/rare tools (`expand_query`, `scene_moment`, `find_names`, `read_chapter`) and replaces verbose schemas with crisp 9-tool schemas + `COMPACT_SYSTEM_PROMPT`, cutting Turn 1 prompt tokens nearly in half (`4,484 → 2,382`).
  - Switched `verification_mode` to `"off"` after `QA8` showed two false rejections from the compact gated verifier (`+18.5s`), verified on both `QA8` (`0.975`, `-36.4%`) and `QA9` ("who killed Harriet?": `1.000`, `48.80s → 17.42s`, `-64.3%`).
- **Smoke (`QA28`, `51c4a820`):** `26.03s` vs `42.61s` baseline (`-16.58s`, **-38.9%**), `1.000` correctness; Turn 1 prompt `2,382` tokens, Turn 5 `6.93s`.
- **Expanded (5 Qs, `97cf8f35` + `QA8`/`QA9` `031a3341`):**
  - `QA7`: `12.15s` vs `26.02s` (`-13.87s`, **-53.3%**, 2 calls, `1.000`)
  - `QA8`: `29.82s` vs `46.92s` (`-17.10s`, **-36.4%**, 4 calls, `0.975`)
  - `QA10`: `31.30s` vs `48.77s` (`-17.47s`, **-35.8%**, 5 calls, `1.000`)
  - `QA18`: `25.72s` vs `42.86s` (`-17.14s`, **-40.0%**, 2 calls, `0.967`)
  - `QA28`: `22.21s` vs `42.61s` (`-20.40s`, **-47.9%**, 5 calls, `1.000`)
  - (Bonus false-premise check `QA9`: `17.42s` vs `48.80s`, **-64.3%**, 3 calls, `1.000`)
  - **Total:** `121.20s` (`24.24s` avg) vs `207.18s` (`41.44s` avg) → **-85.98s (-41.5%)**
  - **Mean correctness:** `0.9883` vs `0.995` (`-0.0067`, PASS)








