# Final Compounded Experiment — Results Analysis & Next-Step Notes

Notes evaluating the 4-dataset final compounded runs (`docs/latency-improvements/configs/final-compounded.json`, see `docs/latency-improvements/experiment-log.md`) and their `qm_*` quality evaluations (`data/millennium/quality-evaluations/latency-final-step6d-*-qm-2026-12-09.json`).

Overall, the results are **very strong**—not just faster, they are the **highest local-model correctness and faithfulness numbers in the experiment DB** across all 4 datasets, and beat `v2.20` `gpt-6-luna` on correctness in 3 of 4 datasets. At the same time, there are **3 clear weak spots** worth noting for future iterations.

---

## What Went Really Well

1. **Correctness (`answer_correctness_v2`) beat every prior local run—and `gpt-6-luna` on 3/4 datasets:**
   - `QA.csv`: **`0.9525`** (vs `0.8942` `v2.20 qwen4:35b-a3b`, `0.8058` `v2.20 qwen3.6:35b`, `0.9192` `v2.20 gpt-6-luna`)
   - `set3`: **`0.9477`** (vs `0.9156` `v2.20 qwen3.6:35b`, `0.8444` `v2.20 gpt-6-luna`)
   - `right-set-3`: **`0.9406`** (vs `0.8168` `v2.20 qwen3.6:35b`, `0.8509` `v2.18 gpt-6-luna`)
   - `Additional Questions`: **`0.6841`** looks modest on its own, but that set is hard for every model (`0.5424` `v2.20 qwen3.6:35b`, `0.6485` `v2.18 qwen3.6:35b`, `0.6992` `v2.20 gpt-6-luna`).

2. **Faithfulness (`qm_faithfulness_generation`) and relevancy (`qm_relevancy_generation`) jumped massively** compared to the prior `v2.18` `qm_*` baselines in `data/millennium/quality-evaluations/`:
   - `QA.csv`: `0.7423 → 0.9453` (**+0.203**)
   - `set3`: `0.7421 → 0.9022` (**+0.160**), relevancy `0.9608 → 1.0000`
   - `Additional Questions`: `0.6878 → 0.7869` (**+0.099**), relevancy `1.0000`
   - `right-set-3`: `0.8134 → 0.8917` (**+0.078**), relevancy `0.9661 → 1.0000`
   - Step 6d's strict anti-hallucination prompt + scene-index disambiguation clearly paid off.

3. **Latency roughly halved on `QA.csv` (`33.28s → 17.43s`, `-47.6%`)** and dropped substantially on the other 3 sets vs prior local baselines (`Additional Questions` `43–72s → 29.83s`, `right-set-3` `29–57s → 23.40s`, `set3` `30–62s → 29.26s`).

4. **Retrieval `qm_*` metrics improved even though absolute precision numbers look small:**
   - `qm_precision_retrieval_set` (`0.03–0.16`) looks low mainly because passage-level qrels are very sparse (1–2 gold passages per item) while multi-turn search + prefill inspect many passages.
   - Relative to `v2.18`, **precision improved on all 4 datasets** (`+27%` to `+72%`) and **context recall improved on 3 of 4** (`Additional Questions` `0.4444 → 0.6111`, `set3` `0.4231 → 0.5769`, `QA.csv` `0.6367 → 0.6433`; slight dip on `right-set-3` `0.5435 → 0.5217`).

---

## Weak Spots & Next-Step Candidates

1. **`citation_support_v1` dropped on `QA.csv` (`0.8056 → 0.7083`) even though it rose to `0.80–0.83` on the other 3 datasets:**
   - 17/36 items on `QA.csv` scored `< 1.0`, including 4 items (`QA4`, `QA7`, `QA17`, `QA25`) with **`0.9–1.0` correctness but `0.0` citation support** (`n_cites=1–2`).
   - Likely cause: with `verification_mode="off"` + `read_passage` returning a `neighbors` window + `scene_context`, the agent reads the window, answers correctly in 2 calls, and only cites the 1 center passage ID—which by itself does not contain the neighbour sentence or character name that `citation_support_v1` evaluates.
   - Next step: a cheap deterministic check or auto-reminder to cite the exact neighbour/entity-supporting passage IDs (without adding an extra LLM call) could recover `QA.csv` citation support.

2. **`Additional Questions` still has 4–5 items hitting the turn ceiling (`content`, `30–50s`) with low correctness:**
   - Two `0.0`s (`dece0abd` t-shirt, `74355fed` *"how did Mikhail first met Salander"* — also `qm_faithfulness_generation=0.2222`) and two `0.5`s (`8acd68c6` / `2dc486ee` *"how did Mikael found Millennium"*).
   - Typo/query-formulation pattern (`Mikhail` instead of `Mikael`, `found` vs `founded`): `index_prefill` does literal BM25 on the raw question, so misspelled character names miss BM25 on Turn 0 and burn turns recovering.

3. **Faithfulness outliers + latency gap on harder datasets:**
   - Individual faithfulness drops worth spot-checking in Langfuse: `R3-19` (`0.20`), `74355fed` (`0.2222`), `QA25` (`0.50`), and `S3-9` (`0.5556`)—most likely unsupported extra detail or un-cited neighbour facts.
   - `set3` (`29.26s`) and `Additional Questions` (`29.83s`) still average `4.2–4.3` LLM calls vs `3.33` on `QA.csv` (`17.43s`), making those two datasets (plus `QA.csv` citation support) the highest-leverage targets for a follow-up iteration.

---

## Promotion Assessment

- As-is, this compounded configuration is already a major upgrade over `v2.20` on `qwen4:35b-a3b` and a strong candidate for promotion (e.g., `v2.21`).
- If doing one more targeted pass before promoting, fixing the `QA.csv` `citation_support_v1` gap is the easiest, lowest-risk win.
