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
