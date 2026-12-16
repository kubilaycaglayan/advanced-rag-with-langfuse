# Lead 3 Step 2 — Retrieval Latency Experiment Log

## Current status

- **Branch**: `exp/lead3-step2-neon` (cleanly branched from `main` at `eca24dc`)
- **Active question**: Arm A passed 1-item (Q03), 3-item (Q01–Q03), and 5-item (Q01–Q05) gates; running full 36-item `QA.csv` gate
- **Active arm**: Arm A — `disable_unused_indexes` on frozen commit `ad32485` (`derived-v2.30-bc999599`)
- **Next gate**: Full 36-item `QA.csv` Arm A gate, then move to Arm B (repeated retrieval) and Arm C (not-useful retrieval)
- **Pinned configuration**: Dataset `QA.csv`, snapshot `2026-12-09T20:35:17.048000+00:00`, baseline pipeline `v2.30` (`pipeline-v2.30-d36309ce`), evaluator `answer_correctness_v2`, cache mode `bypass`
- **Cold/warm control**: Both `qwen4:35b-a3b` (`num_ctx=16384`) and `qwen3:8b` (`num_ctx=8192`) are explicitly warmed with `keep_alive="30m"` before every matched run; `load_ms` is recorded on every run to verify zero cold-load distortion.

## Completed v2.30 Full QA.csv Baseline Reference

- Langfuse run: [af24b78f9a89c758](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/af24b78f9a89c758) · Execution: `e07587ae-0b36-45eb-8e80-d80705188cb5` · Commit: `b12cd1db`
- Results & four index tables: `data/millennium/executions/e07587ae-0b36-45eb-8e80-d80705188cb5/results.json` · Manifest: `data/millennium/executions/e07587ae-0b36-45eb-8e80-d80705188cb5/manifest.json`
- Mean wall time: **16.41 s** (median **15.89 s**, range 3.04–38.07 s); Mean correctness: **0.9662** (36/36 scored, 0 failures)
- Latency decomposition across 36 questions: **15.03 s LLM (91.6%)** = 6.02 s prompt eval (16,943 ptok/q) + 8.60 s decode (411 ctok/q) + 0.27 s cold load on item #1; **1.38 s non-LLM (8.4%)**; **3.14 LLM turns/question**
- Per-index contribution on full QA.csv (711 logical accesses total; 51 useful new, 316 useful repeated, 344 not useful):
  - `entity_cards`: 87 accesses (36/36 qs), **0 useful**, 507 ms; `entity_card` & `find_connections` tools called **0 times** across all 36 questions
  - `entity_fact_sources`: 2 accesses (1/36 q), **0 useful**, 111 ms
  - `passage_name_statistics`: 85+ accesses (36/36 qs), **0 useful**, 244+ ms; **0/36** questions had name normalization changes
  - `passage_collection`: 414 accesses (36/36 qs), 24 useful new, 253 useful repeated, 137 not useful; **122 of 282 `passage_read` events (43.3%) are 100%-duplicate subset reads** (including 71 redundant `rehydrate_rows` scans in `dispatch.py` on cache bypass)
  - `scene_collection`: 123 accesses (36/36 qs), 27 useful new, 63 useful repeated, 33 not useful; `initial_scene_probe` hit cited passages on 15/36 qs (rerank score >= 2.5: 14/25 hit; score < 2.5: 1/11 hit, 10/11 pure noise)

## Run Ledger

| Question and item ID | Gate and arm | Branch and commit | Baseline / candidate Langfuse run and trace links | Wall time and delta | Correctness and delta | Model turns, tool calls, logical accesses, physical requests | Finding and next decision |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Full QA.csv (36 items) | Reference baseline (`v2.30`) | `main` (`b12cd1db`) | Run [af24b78f9a89c758](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/af24b78f9a89c758) | Mean 16.41 s, median 15.89 s | Mean 0.9662 | Mean 3.14 turns, 711 logical accesses | Completed baseline reference for full QA.csv |
| Q01 (`2b47ac9a`) | 1-item Arm A (3 warm pairs) | `exp/lead3-step2-neon` (`ad32485`) | Base [d88a3929](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/d88a392916482b1d)/[153728e8](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/153728e8598d5cb1)/[fb8ce4c1](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/fb8ce4c157eb713f) vs Arm A [1fc168c4](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/1fc168c490284c43)/[4579cc90](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/4579cc90d2684076)/[8360c4b5](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/8360c4b5c2968086) | Med 27.04 → 32.28 s (+5.24 s) | Med 1.000 → 0.975 | Base idx 31/31/19 vs Arm A 24/28/27 (0 unused) | Unused accesses eliminated, Call-1 −147 tok, but Q01 shifted to k=10; check Q02–Q04 |
| Q02 (`2e5eecdb`) | 1-item Arm A (pair 1) | `exp/lead3-step2-neon` (`ad32485`) | Base [4f8697cc](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/4f8697cc18615277) vs Arm A [8715d8b4](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/8715d8b471ab8210) | 20.81 → 31.33 s (+10.52 s) | 0.900 → 1.000 (+0.100) | 3→5 turns, 46→25 idx, Call-1 4550→3026 | Removing `entity_cards` skipped `sequence_precheck`; improved corr but added turns in pair 1 |
| Q03 (`5491526c`) | 1-item Arm A (3 warm pairs) | `exp/lead3-step2-neon` (`ad32485`) | Base [50fcf7f1](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/50fcf7f13b0fdcbe)/[93f94394](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/93f94394e7f60cdd)/[7ccdb513](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/7ccdb513c6e86720) vs Arm A [d76431b5](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/d76431b5a5484ee1)/[3583ddf7](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/3583ddf7fa2376ac)/[146126a0](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/146126a00b64bbf0) | Med 29.03 → 22.28 s (**−6.75 s, −23.3%**) | 1.000 → 1.000 (cite 0.67→1.0) | 5→4 turns, 27/27/35→19/19/19 idx, Call-1 −239 tok | **1-item PASS**; expand frozen `ad32485` to 3-item gate |
| Q04 (`72d2d675`) | 1-item Arm A check | `exp/lead3-step2-neon` (`ad32485`) | Base [203c4bec](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/203c4bec6ec2b566) vs Arm A [67d3716e](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/67d3716e5e26950c) | 21.06 → 18.38 s (**−2.68 s, −12.7%**) | 0.950 → 0.950 (cite 0.5→1.0) | 4→2 turns, 19→12 idx, 20→10 qd | Confirms removing noisy entity-card lead speeds up Q04 |
| Q01–Q03 (3 items) | 3-item Arm A gate | `exp/lead3-step2-neon` (`ad32485`) | Base [762f17a4](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/762f17a465b500a7) vs Arm A [331d93c9](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/331d93c9a7e14228) | Mean 28.91 → 25.55 s (**−11.6%**); Med −22.0% | Mean 0.9833 → 0.9917 (+0.0084) | 114→58 idx (−49%), nu 63→12 (−81%), 42→27 qd | **3-item PASS**; expand frozen `ad32485` to 5-item gate |
| Q01–Q05 (5 items) | 5-item Arm A gate | `exp/lead3-step2-neon` (`ad32485`) | Base [78ba79bf](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/78ba79bfe398ded7) vs Arm A [d391d38c](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/d391d38c65926e47) | Mean 20.78 → 18.41 s (**−11.4%**); Med −19.1% | Mean 0.9850 → 0.9867 (+0.0017; cite 0.6→0.7) | 147→77 idx (−48%), nu 72→13 (−82%), 51→34 qd | **5-item PASS**; expand frozen `ad32485` to full 36-item QA.csv |
| Full QA.csv (36 items) | Full QA.csv Arm A1 gate | `exp/lead3-step2-neon` (`ad32485`) | Base [af24b78f](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/af24b78f9a89c758) vs Arm A1 [9ffc195c](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/9ffc195c03c212c0) | Mean 16.41 → 14.67 s (**−10.6%**; warm-adj 16.14 → 14.66 s, **−9.2%**); Med 15.89 → 14.70 s (**−7.5%**); 26/36 faster | Mean 0.9662 → 0.9558 (−0.0104, within ≤0.05) | 711→473 idx (−33.5%), nu 344→171 (−50.3%), 0 unused-index accesses | **Fast candidate (−10.6% / −9.2% warm)**, but missed individual ≤0.10 rule on Gottfried Vanger (`1.0→0.5` — disabling `entity_cards` broke `_true_account_precheck`) and Shoot Mikael (`1.0→0.5`). Refine to Arm A2 preserving `_true_account_precheck`. |

## Question Audits

### Q01 (`2b47ac9a-3e55-56e4-b0d2-58dbd9bbf6ee`) — "How does Lisbeth Salander acquire her massive personal fortune?"

- **Baseline trace**: [9b155f1635a92bf309489ea823f44d93](http://127.0.0.1:28420/project/millenium/traces/9b155f1635a92bf309489ea823f44d93) (run [af24b78f9a89c758](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/af24b78f9a89c758))
- **Metrics**: 24.60 s wall (22.86 s LLM: 9.92 s PEval, 12.70 s Eval, 0.01 s load; 1.74 s non-LLM), correctness 1.000, 5 LLM turns, 7 tool calls, 29 logical accesses, 8 Qdrant requests.
- **Turn-by-turn audit**:
  - Pre-Turn 1: `question_normalization` (`name_statistics_lookup`, 0 changes) -> `initial_scene_probe` (rerank score **1.908**, irrelevant scene `ad049dc4` about Lundagatan apartment, **0 cited passages**, ~800 tokens dumped into Turn 1) -> `index_prefill` (BM25 + dense hit `849ff09e` + `entity_cards` lookup/read + `Entity-card leads`).
  - Turn 1 (4.58 s, ptok=2689): `keyword_search("Salander three billion kronor Vanger inheritance fortune")` + `semantic_search("how does Lisbeth Salander become wealthy fortune inheritance")` — hits `8e30edbb` & `849ff09e` (both also triggered `name_statistics_lookup`).
  - Turn 2 (3.66 s, ptok=4177): `read_passage(8e30edbb, before=3, after=3)` + `read_passage(849ff09e, before=0, after=3)` — each caused **4 logical accesses** (`id_read` + `window_read` + `scene_member_lookup` + redundant `dispatch.py` `id_read` rehydrate) and added 2,355 prompt tokens (+2.36 s PEval).
  - Turn 3 (3.50 s, ptok=6532): `semantic_search("Salander stole money from Wennerström accounts hacked transferred fortune")` — hits decisive passages `5492316a` and `b67198f9`.
  - Turn 4 (3.37 s, ptok=7324): `read_passage(5492316a, before=3, after=5)` + `read_passage(b67198f9, before=3, after=5)` — again 8 logical accesses and +2,639 prompt tokens (+2.72 s PEval).
  - Turn 5 (7.75 s, ptok=9963): Final plain-text answer citing `[5492316a]`, `[b67198f9]`, `[8e30edbb]`, `[849ff09e]`.
- **Observed opportunities**:
  - **Arm A (unused indexes)**: Remove `entity_cards`, `entity_fact_sources`, `passage_name_statistics` completely from tool schemas (`entity_card`, `find_connections`), prefill (`Entity-card leads`), normalization, and search `name_hints`. On Q01 this removes 7 zero-value accesses (`entity_cards` × 2, `name_statistics` × 5), removes 2 unused tool schemas from every prompt, and trims `Entity-card leads` from Turn 1.
  - **Arm B (repeated retrieval)**: Eliminate redundant `dispatch.py` rehydrate reads, combine `resolve_passage_id` + `read_window`, deduplicate already-shown neighbours/passages/scenes and repeat searches within the same question.
  - **Arm C (not-useful retrieval)**: Gate `initial_scene_probe` on cross-encoder rerank score (`score >= 2.5`) so irrelevant scenes (like Q01's `1.908` Lundagatan scene) are not dumped into Turn 1, prune noisy prefill/precheck output, and curb redundant trailing searches once decisive evidence is present.

### Q02 (`2e5eecdb-66bc-5c47-b700-f3f46a6f169d`) — "what happened to martin vanger? who killed him?"

- **Baseline trace**: [1d9fa915c261e5b00d302c30065d7722](http://127.0.0.1:28420/project/millenium/traces/1d9fa915c261e5b00d302c30065d7722)
- **Metrics**: 22.10 s wall (19.72 s LLM: 6.85 s PEval, 12.75 s Eval; 2.38 s non-LLM), correctness 0.925, 3 LLM turns, 4 tool calls, 46 logical accesses, 9 Qdrant requests.
- **Findings**: `initial_scene_probe` scored **6.765** and delivered 4 cited passages (all < 500 chars complete!), yet `sequence_precheck` ran **24 logical accesses** (3 dense scene searches + 17 passage reads + entity lookups) and dumped ~1,800 tokens into Turn 1 (pushing Call 1 to **4,552 tokens / 4.30 s PEval**) with **0 cited hits**. Agent also re-read `2c286127` (already complete at 447 chars in `initial_scene_probe`).

### Q03 (`5491526c-fa73-57bc-98c7-9bfc36fbf9a7`) — "Does Mikael have savior complex?"

- **Baseline trace**: [6280a150018cfb4e7e87cd2377fd364d](http://127.0.0.1:28420/project/millenium/traces/6280a150018cfb4e7e87cd2377fd364d)
- **Metrics**: 26.71 s wall (25.31 s LLM: 11.15 s PEval, 13.93 s Eval; 1.40 s non-LLM), correctness 1.000, 5 LLM turns, 8 tool calls, 31 logical accesses, 7 Qdrant requests.
- **Findings**: `initial_scene_probe` scored **-0.327** (irrelevant scene, 0 cited hits, ~800 tokens dumped into Turn 1). Turn 3 ran 2 extra searches (`semantic_search` + `keyword_search`) with **0 cited hits** after Turn 2 had already read the key passages.

### Q04 (`72d2d675-3064-51e5-afb2-47bb226b49f2`) — "What does Salander ultimately demand from Bjurman?"

- **Baseline trace**: [37fecbdccb3bead96012b3da6e0421ac](http://127.0.0.1:28420/project/millenium/traces/37fecbdccb3bead96012b3da6e0421ac)
- **Metrics**: 21.95 s wall (21.04 s LLM: 4.66 s PEval, 16.22 s Eval; 0.91 s non-LLM), correctness 0.967, 3 LLM turns, 5 tool calls, 23 logical accesses, 6 Qdrant requests.
- **Findings**: `initial_scene_probe` scored **7.892** and ALREADY contained all 5 cited passages (3 complete < 500 chars, 2 truncated at 500 of 652/740 chars). Yet the agent spent 2 extra turns calling `read_passage` on 4 of those same passages with heavily overlapping neighbours and 4 repeated Qdrant `scene_member_lookup` scrolls.

### Q05 (`9cec0dd1-4ede-5f14-8162-8de3c76938a8`) — "when was she wearing the armageddon shirt?"

- **Baseline trace**: [2299a44506b41f4883c1a0b0c3f9ea35](http://127.0.0.1:28420/project/millenium/traces/2299a44506b41f4883c1a0b0c3f9ea35)
- **Metrics**: 9.54 s wall (8.89 s LLM: 3.94 s PEval, 4.86 s Eval; 0.65 s non-LLM), correctness 1.000, 2 LLM turns, 2 tool calls, 11 logical accesses.
- **Findings**: `initial_scene_probe` scored **-9.273** (completely irrelevant scene, 0 cited hits, ~800 tokens dumped into Turn 1). `index_prefill` BM25 found `a1dd6e66` immediately; one `read_passage` completed the answer.
