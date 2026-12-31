# Repeat-Run Variance & Cache-Leak Audit (2026-12-31)

## Question

Across repeated `v2.65` runs on the same model and dataset, why did subsequent runs appear to achieve higher correctness scores — is it an application cache hit, a state leak, or random variation?

## Verdict

There is **no application cache leak** and **no statistically significant upward drift** across repeated runs. The apparent upward pattern in the Dec 29–31 `v2.65` re-runs is explained by **regression to the mean + max-of-K selection bias** layered on top of **four concrete sources of non-determinism** (including one `PYTHONHASHSEED` tie-breaking bug in snippet construction and an Ollama KV-cache effect that speeds up latency on small datasets).

---

## 1. Global Hypothesis Test Across Historical Repeat Groups

Every completed full-dataset execution in `data/millennium/executions/` and `data/thealienist/executions/` (`n >= 5` items, `completed_item_count == dataset_item_count`) was grouped strictly by identical `(corpus, pipeline_id, dataset_name, dataset_snapshot.sha256, evaluator_id)`, yielding **35 identical-config repeat groups** (`93` consecutive run pairs, `812` consecutive item pairs).

| Slice | Pairs (`n`) | Up / Down / Flat | Mean Delta | SD | t-stat | Interpretation |
| :--- | ---: | :--- | ---: | ---: | ---: | :--- |
| All adjacent repeat pairs | 93 | 45 / 32 / 16 | +0.0029 | 0.0772 | +0.37 | No upward drift (`p ≈ 0.71`) |
| Step 1 → 2 only | 35 | 19 / 10 / 6 | +0.0051 | 0.0812 | +0.37 | No upward drift (`p ≈ 0.71`) |
| Later steps (2 → 3, 3 → 4, …) | 58 | 26 / 22 / 10 | +0.0016 | 0.0754 | +0.17 | No upward drift (`p ≈ 0.87`) |
| `cache_mode="bypass"` pairs only | 42 | 20 / 14 / 8 | +0.0055 | 0.0724 | +0.49 | No drift |
| Non-bypass (`refresh` / `use`) pairs | 51 | 25 / 18 / 8 | +0.0009 | 0.0817 | +0.08 | No drift |
| Full datasets (`n >= 11`) pairs | 24 | 17 / 6 / 1 | +0.0151 | 0.0704 | +1.05 | Not statistically significant |
| **Step 1 → 2 when Run 1 < 0.90** | **16** | **14 / 1 / 1** | **+0.0457** | **0.0861** | **+2.12** | **Regression up toward mean** |
| **Step 1 → 2 when Run 1 ≥ 0.90** | **19** | **5 / 9 / 5** | **−0.0292** | **0.0597** | **−2.13** | **Regression down toward mean** |

### Item-Level Breakdown (812 Consecutive Item Pairs)

| Category | Item Pairs | Up / Down | Notes |
| :--- | ---: | :--- | :--- |
| Same answer, same score | 145 | — | Stable |
| Same answer, different score (pure judge noise) | 3 | 2 / 1 | `qwen3:8b` judge flipped on byte-identical prompts |
| Different answer, same score | 391 | — | Equivalent answers |
| Different answer, different score (agent variance) | 273 | 134 / 139 | 49.1% up / 50.9% down (symmetric coin flip) |
| Cache hits in second run (`answer_cache_status == "hit"`) | 5 | — | Exclusively in historical `cache_mode="use"` runs (`0` in `bypass`) |

### Regression to the Mean & Max-of-K Inflation (Dec 29–31 `v2.65` Repeats)

In this session, repeat runs were disproportionately triggered on datasets whose Run 1 appeared unexpectedly low (`Additional Questions` `0.7864`, `set3` `0.8639`, Alienist `gpt-6.2-sol` `0.7857`). When a high Run 1 was re-run (Alienist `qwen4` `0.9643`), Run 2 dropped by `−0.1072` to `0.8571`. Selecting `max` over `k = 3–4` noisy runs systematically inflates the reported score above the run mean:

| Group | Runs (`k`) | Run 1 | Run Sequence | Mean | Max | Max − Mean | Range |
| :--- | ---: | ---: | :--- | ---: | ---: | ---: | ---: |
| Millennium `Additional Questions` (`qwen4:35b-a3b`) | 4 | 0.7864 | `0.7864, 0.9273, 0.9273, 0.9364` | 0.8943 | 0.9364 | +0.0420 | 0.1500 |
| Millennium `set3` (`qwen4:35b-a3b`) | 4 | 0.8639 | `0.8639, 0.8980, 0.8383, 0.9083` | 0.8771 | 0.9083 | +0.0312 | 0.0700 |
| Alienist `set-1` (`gpt-6.2-sol`, `low`) | 4 | 0.7857 | `0.7857, 0.8214, 0.9286, 0.8214` | 0.8393 | 0.9286 | +0.0893 | 0.1429 |
| Alienist `set-1` (`qwen4:35b-a3b`) | 3 | 0.9643 | `0.9643, 0.8571, 1.0000` | 0.9405 | 1.0000 | +0.0595 | 0.1429 |

---

## 2. Root-Cause Audit

### A. Application & Redis Cache Leak — Ruled Out
- Every `v2.65` experiment ran with `cache_mode="bypass"`.
- In `app/experiments/execution.py` (lines 94–98, 158–159, 215) and `app/cache/intermediate.py` (line 85), `cache_mode="bypass"` disables both Redis answer-cache lookup/write and all intermediate Redis cache layers (`answer_cache_status="bypassed"` on every item).
- Direct Langfuse trace comparison confirmed byte-for-byte identical Turn-0 prompt strings across all four runs (`r1_dec29 == r2_dec31 == r3_dec31 == r4_dec31` = `True`):
  - `Additional Questions` item `e43e2f16`: `moment description` (949 chars), `moment scene choice` (7,792 chars), and Turn-0 `query agent model` input (17,717 chars) were 100% identical between `r1` (`score=0.0`) and `r2` (`score=1.0`).
  - `set3` item `7e3cbf3d`: Turn-0 input (13,634 chars) was 100% identical across all 4 runs.
  - `set3` item `15f283dc`: Turn-0 input (11,902 chars) was 100% identical across all 4 runs.

### B. Ollama KV-Cache Prefix Boundary & GPU Floating-Point Non-Determinism — Confirmed (Major)
- `app/models/agent.py` (line 68) calls Ollama (`v0.40.25`, ROCm GPU) with `options={"temperature": 0, ...}` and no explicit `seed`.
- Even on 100% byte-identical Turn-0 prompts, Ollama produced different Turn-0 outputs whenever KV-cache prefix reuse changed the prefill batch size/alignment (which perturbs GPU floating-point reduction order and flips marginal MoE router / argmax logits in `qwen4:35b-a3b`):
  - In `set3`, between `r2` (`08f2c67f`) and `r3` (`a87aee4b`), `prompt_eval_ms` dropped by `467–581 ms` on items 0, 1, and 7 (`3534 → 3067 ms`, `3268 → 2749 ms`, `3015 → 2434 ms`), and 8 of 15 items diverged on `call 0` despite identical `call 0` prompts.
  - Between `r3` (`a87aee4b`) and `r4` (`a862b58c`), both runs hit the exact same KV-cache prefix alignment (`3067` vs `3073 ms`, `2749` vs `2733 ms`, `2434` vs `2428 ms`), and **all 15 of 15 answers were 100% bit-for-bit identical** (`42` calls, `199,635` prompt tokens, `7,617` completion tokens in both runs).
- **Latency artifact on small datasets (`Additional Questions`, 11 items):**
  - All 11 Turn-0 prompts fit inside Ollama's multi-slot KV cache, so on back-to-back repeats inside the same session `prompt_eval_ms` dropped from `2,715–4,015 ms` (`r2`) to `52–82 ms` (`r3` on 10/11 items, `r4` on 11/11 items).
  - That Ollama KV-cache reuse — not an application cache hit — explains the latency drop from `13.80 s` (`r2`) to `10.70 s` (`r3`) and `10.43 s` (`r4`). `r2` (`13.80 s`) reflects true cold-KV latency; `r2` already scored `0.9273` cold, confirming the KV cache did not inflate correctness.
  - `set3` (`15` items) evicted LRU entries before wrapping around (`1,748–3,073 ms` across `r2`/`r3`/`r4`), so it did not exhibit the same latency speedup.

### C. Code Bug: `PYTHONHASHSEED` Non-Determinism in `query_centered_passage` — Confirmed
- In `app/agent/latency.py` (lines 938–942):
  ```python
  terms = sorted(
      {w for w in keywords(query) if len(w) >= 3},
      key=len,
      reverse=True,
  )
  ```
- Sorting a Python `set` solely by `len` leaves equal-length query terms ordered by `PYTHONHASHSEED`, which changes across container restarts.
- Observed impact on `set3` item `63be7c48` (`"Why Mikael agreed to work for Henrik?"`, where `"Mikael"`, `"agreed"`, and `"Henrik"` are all 6 characters):
  - Dec 29 (`r1`, container 1): passage `[343ad937]` centered around `"Mikael"` (`"…Martin Vanger… Mikael, we'll have to talk…"`), total Turn-0 prompt `3,628` tokens → `score = 0.10`.
  - Dec 31 (`r2`, `r3`, `r4`, single container = single `PYTHONHASHSEED`): passage `[343ad937]` centered around `"Henrik"` (`"…the assignment that Henrik gave me…"`), total Turn-0 prompt `3,613` tokens → `score = 0.95 / 1.00 / 1.00`.
- Fix: deterministic tie-breaking, e.g. `key=lambda w: (-len(w), w)` (or preserving query order).

### D. Judge (`qwen3:8b`) Non-Determinism on Byte-Identical Answers — Confirmed
- `app/evaluation/judges.py` (line 220) invokes local Ollama `qwen3:8b` with `"options": {"temperature": 0}` and no `seed`.
- On `set3` item `7e3cbf3d` between `r3` (`ed9a3b28910645e589b06bb698acb301`) and `r4` (`07119bee061882167038820536671f2f`):
  - Both the 725-char answer and the full `answer_correctness_v2` judge prompt were 100% byte-identical (`r3 == r4 judge_in: True`).
  - In `r3`, `qwen3:8b` graded `A1` as `"missing"` (`score = 0.0`).
  - In `r4`, `qwen3:8b` graded `A1` as `"present"` (`score = 1.0`).
  - That single judge flip swung the entire 15-item `set3` average by **`+0.0667`** (`0.8383 → 0.9083`).
- On `set3` item `3fc5cd25`, the exact same 404-char answer scored `1.0`, `0.95`, and `1.0` across `r2`, `r3`, and `r4`.

### E. OpenAI `gpt-6.2-sol` Responses API Stochasticity — Confirmed (Expected)
- `app/models/agent.py` (lines 409–411) sends `/v1/responses` with `"reasoning": {"effort": "low"}` and no `temperature` parameter (reasoning models sample stochastically).
- On Alienist `set-1`, answers differed across all 4 runs and scores oscillated symmetrically around the mean (`0.7857 → 0.8214 → 0.9286 → 0.8214`).

---

## 3. Audited Executions

| Corpus / Dataset | Model | Run | Execution ID | Correctness | Mean Latency (s) |
| :--- | :--- | :--- | :--- | ---: | ---: |
| Millennium `Additional Questions` | `qwen4:35b-a3b` | r1 (Dec 29) | `7974d6ca-ab11-4709-afc0-305af498702d` | 0.7864 | 13.13 |
| Millennium `Additional Questions` | `qwen4:35b-a3b` | r2 (Dec 31) | `7ea0d028-5b90-4ce7-984c-449aa0e495bc` | 0.9273 | 13.80 |
| Millennium `Additional Questions` | `qwen4:35b-a3b` | r3 (Dec 31) | `7866e4be-f75d-4442-a2dc-5ab0b4aabe6d` | 0.9273 | 10.70 |
| Millennium `Additional Questions` | `qwen4:35b-a3b` | r4 (Dec 31) | `d784ef36-1d04-4fb2-875f-8df62f61d78f` | 0.9364 | 10.43 |
| Millennium `set3` | `qwen4:35b-a3b` | r1 (Dec 29) | `8b7e645b-73f6-4660-a206-677f6a8301f4` | 0.8639 | 14.10 |
| Millennium `set3` | `qwen4:35b-a3b` | r2 (Dec 31) | `08f2c67f-18a9-4621-97a2-dc7abfd1e62d` | 0.8980 | 15.18 |
| Millennium `set3` | `qwen4:35b-a3b` | r3 (Dec 31) | `a87aee4b-77f0-41d2-a580-ad19241fe06d` | 0.8383 | 15.96 |
| Millennium `set3` | `qwen4:35b-a3b` | r4 (Dec 31) | `a862b58c-e26b-4eb4-a686-df6bc76c23dd` | 0.9083 | 15.94 |
| The Alienist `set-1` | `qwen4:35b-a3b` | r1 (Dec 29) | `5d96c75c-990f-4f63-b748-e821f2deae26` | 0.9643 | 12.98 |
| The Alienist `set-1` | `qwen4:35b-a3b` | r2 (Dec 29) | `7860e79d-6e11-45a3-a54f-d3d40fe670b5` | 0.8571 | 13.04 |
| The Alienist `set-1` | `qwen4:35b-a3b` | r3 (Dec 29) | `84e52b9a-f1f6-46bc-bea0-9b738597ddcb` | 1.0000 | 12.85 |
| The Alienist `set-1` | `gpt-6.2-sol` (`low`) | r1 (Dec 31) | `0f38d3f5-030f-4c71-9e9c-f9633823c0a8` | 0.7857 | 4.33 |
| The Alienist `set-1` | `gpt-6.2-sol` (`low`) | r2 (Dec 31) | `c665f73e-3bc9-47e8-a17c-41b918562d8b` | 0.8214 | 4.26 |
| The Alienist `set-1` | `gpt-6.2-sol` (`low`) | r3 (Dec 31) | `f323ca12-14ec-4bf5-abf0-80c8593deb48` | 0.9286 | 4.50 |
| The Alienist `set-1` | `gpt-6.2-sol` (`low`) | r4 (Dec 31) | `e4c1e209-44fc-4b03-8cee-6c658f34737d` | 0.8214 | 4.69 |

---

## 4. Recommendations

1. **Leaderboard reporting:** For multi-run evaluations, archive the **median** run (not the maximum) to avoid `+0.03` to `+0.09` max-of-K inflation.
2. **Latency measurement on small datasets (≤11 items):** Treat back-to-back repeats within the same Ollama session as KV-cache-warmed (`52–82 ms` prompt eval) and report latency from the first warmed pass (`r2`) rather than subsequent KV-cached passes (`r3`/`r4`).
3. **Deterministic snippet tie-breaking:** Fix `query_centered_passage` in `app/agent/latency.py` (lines 938–942) to break equal-length ties deterministically (`key=lambda w: (-len(w), w)`).
