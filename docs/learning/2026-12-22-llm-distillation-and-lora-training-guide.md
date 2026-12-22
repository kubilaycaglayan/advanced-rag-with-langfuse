# Learning Guide: LLM Distillation, Anti-Leakage, Tool-Use RAG & LoRA Training

**Date:** 2026-12-22  
**Context:** Grounded in our `v2.33` Track 3 distillation run (`Qwen3-8B` LoRA trained from `qwen4:35b-a3b` teacher trajectories), paired with general LLM engineering principles.

---

## 1. How Does the Anti-Leakage Filter Work?

### The General LLM Concept: Data Contamination
In machine learning, **data leakage** (or **benchmark contamination**) happens when questions from your test set—or close paraphrases of them—sneak into your training data. If that happens, your evaluation score stops measuring whether the model actually learned the skill; instead, it only measures whether the model memorized the exam.

In production LLM pipelines, strong decontamination uses **two layers of defense**:
1. **Lexical filtering (surface text):** catches exact matches and minor formatting differences (casing, punctuation, extra spaces).
2. **Semantic filtering (embeddings):** catches paraphrases that use completely different words to ask the exact same question.

### How It Works in Our Pipeline
Our filter lives in `scripts/distillation/holdout.py` and `scripts/distillation/screen.py` and runs **before** any teacher trajectory is collected:

1. **Freeze the exam (`holdout.json`):** We collect all **108 held-out questions** (90 benchmark questions across 4 datasets + 14 second-corpus questions + 4 interactive UI replay questions) and lock them with a SHA-256 checksum—storing *only* the question text, never the reference answers.
2. **Layer 1 — Normalized Exact Match:** Both the candidate question and every held-out question are stripped down to lowercase alphanumeric characters (`normalized()`). If there is a match, the candidate is dropped as `exact_match`.
3. **Layer 2 — Semantic Cosine Similarity (`<= 0.80`):** Every question is converted into a normalized vector using our pinned MiniLM sentence embedding model. We compute the cosine similarity (`vectors @ holdout_vectors.T`) between each synthetic candidate and all 108 held-out questions:
   - `1.00` = identical meaning
   - `> 0.80` = too close (likely a paraphrase of a test question) → **REJECTED (`evaluation_similarity`)**
   - `<= 0.80` = safely distinct → **ALLOWED**
4. **Layer 3 — Synthetic-to-Synthetic Deduplication (`<= 0.90`):** Even if a candidate is different from the test set, we also check it against previously accepted synthetic questions. Exact duplicates (`duplicate`) or near-duplicates above `0.90` cosine (`synthetic_similarity`) are dropped so the model doesn't overfit repeated phrasings.
5. **Layer 4 — Grouped Train/Validation Split:** When splitting our final 403 trajectories into 90% train (364 questions) and 10% validation (39 questions), we group by **question**, never by individual turn—so Turn 1 of a question can never appear in train while Turn 2 is in validation.

### Concrete Example

Suppose the frozen evaluation set contains:
> **Held-out eval question:** *"Who helped Mikael figure out the phone numbers in Harriet's diary?"*

Now imagine our synthetic question generator creates three candidates:

| Candidate Synthetic Question | Normalized Exact Match? | Highest Cosine Similarity | Decision | Why |
| --- | :---: | ---: | --- | --- |
| *"who helped mikael figure out the phone numbers in harriets diary"* | Yes | `0.99` | **Rejected (`exact_match`)** | Same text once punctuation/case are removed. |
| *"Which person assisted Blomkvist in decoding the telephone digits written in Harriet's notebook?"* | No | `0.86` | **Rejected (`evaluation_similarity`)** | Different words, same meaning—embedding catches the paraphrase (`0.86 > 0.80`). |
| *"What two explanations does Edklinth offer for why knowledge of the defection may not have reached the Prime Minister?"* | No | `0.50` | **Accepted** | Distinct topic and phrasing (`0.50 <= 0.80`). |

**Real numbers from our Track 3 run:** Out of **801** generated Millennium candidates, 59 failed reference checks and **3** were caught and dropped by the `> 0.80` semantic similarity filter. Among the **739** accepted questions, the closest one to any held-out question had a cosine similarity of **`0.7685`**.

---

## 2. What Are "Cleaned Synthetic Examples"?

### The General LLM Concept: Synthetic Distillation + Rejection Sampling + Trajectory Curation
When you fine-tune a small "student" model to imitate a bigger, smarter "teacher" model (**knowledge distillation**), you don't just dump raw teacher logs into training. Even strong models make mistakes, ramble before calling tools, take unnecessary detours, or forget citations.

Modern agent training pipelines combine three standard techniques:
1. **Synthetic Data Generation:** Use an LLM to invent realistic new tasks grounded in your source documents.
2. **Rejection Sampling:** Run the teacher on those tasks, grade every run automatically, and **throw away** everything below a strict quality bar.
3. **Trajectory Cleaning (Surgery):** Edit the winning runs so the student learns *only* the ideal behavior—removing teacher habits you don't want it to inherit.

### How Our Pipeline Cleans Each Example
In `scripts/distillation/trajectories.py` and `scripts/distillation/tokens.py`, every synthetic question goes through four stages:

1. **Strict Quality Filter (Rejection Sampling):** Run the question through `v2.33` (`qwen4:35b-a3b`). Keep the trajectory **only** if:
   - `answer_correctness_v2 >= 0.9`
   - `citation_support_v1 == 1.0` (or valid uncited abstention for unanswerable questions)
   - Zero tool errors, zero rejected drafts, zero fallback finalizers.
   - *(In our run, 739 screened questions → **403 verified trajectories**; 336 were thrown away.)*
2. **Strip Pre-Tool Prose (Zero-Prose Cleaning):** On every assistant turn that invokes a tool, we wipe `message["content"] = ""` while keeping the exact structured `tool_calls`. In our dataset, this surgically removed pre-tool chatter from **250 tool turns**—teaching `Qwen3-8B` to jump straight to `<tool_call>` with zero wasted tokens.
3. **Parallel Turn Compression:** If Turn 1 and Turn 2 both issued independent search calls whose arguments only used words already present in the initial prompt, `independent_batch()` merges them into one parallel Turn-1 batch and replays the conversation against the live local indexes to prove the final answer stays identical (5 trajectories were compressed and verified this way).
4. **Citation & Format Hygiene + Assistant-Only Loss Masking:**
   - Replace display labels `[E1]` back with the exact 8-character hex passage IDs (`[c0b127d8]`) that appeared in the tool outputs, and verify every cited ID was actually observed in the conversation.
   - Strip robotic preambles (`"Certainly,"`, `"Of course,"`) and reject any `<think>` or raw protocol leaks.
   - During tokenization (`tokens.py`), set training labels to **`-100`** on all `system`, `user`, and `tool` tokens. In PyTorch's cross-entropy loss, `-100` means *"ignore this token."* The model reads the full context, but only updates its weights to predict **its own assistant turns**.

### Concrete Before vs. After Example

**Before cleaning (raw teacher run):**
```text
[system]  You answer questions strictly from retrieved passages... (+ tool schemas)
[user]    According to Edklinth, what are the two possible explanations he offers...
[user]    Initial index retrieval: [28ec086e] ... [c0b127d8] ... (snippet cut off)
[assistant]
  content:    "Let me read passage c0b127d8 in full so I can check both explanations carefully."  <-- SLOW PROSE!
  tool_calls: [{"name": "read_passage", "arguments": {"id": "c0b127d8"}}]
[tool]    [c0b127d8] full passage text + neighbours...
[assistant]
  content:    "Certainly! Edklinth offers two possible explanations. First, ... [E1]."           <-- FILLER + DISPLAY LABEL
```

**After cleaning (what `Qwen3-8B` actually trains on):**
```text
[system]    (masked: label = -100)  System prompt + exact Ollama-ordered tool schemas
[user]      (masked: label = -100)  Question + initial index retrieval
[assistant] (TRAINED!)
  content:    ""                                                                                <-- ZERO PROSE!
  tool_calls: [{"name": "read_passage", "arguments": {"id": "c0b127d8"}}]
[tool]      (masked: label = -100)  [c0b127d8] full passage text + neighbours...
[assistant] (TRAINED!)
  content:    "Edklinth offers two possible explanations. First, ... [c0b127d8]."               <-- CLEAN + EXACT HEX ID
```

Notice what the student learns: *"When a snippet is cut off, immediately emit `<tool_call>` for `read_passage` with no chatter; once the full passage arrives, write a direct answer copying the exact `[xxxxxxxx]` ID."*

---

## 3. Tool Calls vs. Memory — And How Do Citations Work?

### The General LLM Concept: Parametric Memory vs. Grounded Tool-Use Policy
Fine-tuning an LLM can serve two completely different goals:

| Goal | What the weights store | Strengths | Weaknesses |
| --- | --- | --- | --- |
| **Memorizing facts** *(parametric knowledge)* | Book plots, dates, character facts baked into weights | Works with no retrieval | Hallucinates, can't cite exact passages, drops accuracy on rare details, hard to update |
| **Teaching a skill** *(procedural / policy distillation)* | **How** to search, read context, detect false premises, and cite retrieved text | High factual accuracy, verifiable citations, works on updated/new indexes | Still requires the fast retrieval step (~0.9 s) |

We already proved empirically that bare memorization fails: `qwen4:35b-a3b` with no RAG scored only **`0.4111`** correctness versus **`0.9283`** with RAG.

### What Our Fine-Tuned `Qwen3-8B` Actually Does
- **Yes—it actively makes tool calls!** In fact, that's the main reason we are fine-tuning it. When we tested the *untrained* stock `qwen3:8b` in Step 3.0, it made **0 tool calls across all 36 `QA.csv` questions**—it lazily tried to answer every question straight from the initial prefill, causing its correctness to crash to **`0.6743`**. Our LoRA fine-tuning teaches it the **tool-use policy** of `qwen4:35b-a3b`: when prefill is enough, answer immediately; when details are missing or cut off, fire `read_passage`, `semantic_search`, `keyword_search`, `search_scenes`, `read_scene`, or `true_account`.
- **It does NOT bring facts from memory.** Every training example reinforces the rule: only state claims explicitly present in the passages inside the current conversation window. Retrieval (BM25 + Qdrant + MiniLM reranker, taking `< 1 s`) remains the single source of truth.
- **Why responses get much faster:**
  1. Smaller model (`8B` vs `35B` MoE) runs faster per prompt/turn.
  2. Zero pre-tool prose means tool turns emit only ~30–40 JSON tokens instead of 100–170 tokens.
  3. Parallelized search calls reduce the total number of round-trips.

### How Citations Collaborate With Retrieval End-to-End

```mermaid
flowchart LR
    Q["User Question"] --> R["Fast Retrieval Indexes<br/>(BM25 + Qdrant + Scenes)"]
    R -->|"Passages tagged [c0b127d8], [28ec086e]"| M["Fine-Tuned Qwen3-8B<br/>(LoRA Agent)"]
    M -->|"Zero-prose tool call<br/>read_passage(c0b127d8)"| R
    R -->|"Full passage + neighbours"| M
    M -->|"Plain text + inline [c0b127d8]"| F["Finalizer (_final in submission.py)"]
    F -->|"1. Verify ID was actually retrieved<br/>2. Drop any hallucinated hex ID<br/>3. Remap [c0b127d8] -> [E1]"| U["Final Answer + Verbatim Evidence List"]
```

1. **Retrieval tags every chunk** with a unique 8-character hex ID (e.g., `[c0b127d8]`) and records the full passage in `state.evidence`.
2. **The fine-tuned model copies exact IDs inline** right after each factual sentence. Because it was trained on 403 verified trajectories where every `[xxxxxxxx]` came verbatim from the tool output, it learns reliable grounded copying rather than inventing IDs.
3. **The deterministic finalizer (`_final()` in `app/agent/submission.py`) enforces safety:** it checks every `[xxxxxxxx]` against `state.evidence`, silently strips any uncollected/hallucinated hex ID, renumbers valid IDs sequentially into clean user-facing `[E1]`, `[E2]`, ..., and attaches the exact source passage rows for the UI and citation judge.

---

## 4. If We Fine-Tune the Next Model, Do We Recreate the Data or Reuse It?

### The General LLM Concept: Decoupling Canonical Data From Tokenization
Good training pipelines separate **what the conversation is** from **how a specific model formats it**:
- **Canonical dataset (`verified.json`):** Plain, model-agnostic JSON containing `messages` (`system`, `user`, `assistant`, `tool`) and `tools` schemas.
- **Model adapter (`tokens.py`):** Converts those JSON messages into the specific model's special tokens (`<|im_start|>`, `<tool_call>`, etc.) and token IDs right when training starts.

### What Happens When We Move to the Next Model

| Scenario | Reuse `verified.json`? | What needs to change? |
| --- | :---: | --- |
| **Same model family** *(e.g. `Qwen3-30B-A3B`, same Qwen3 chat template & tokenizer)* | **Yes — 100% reuse** | Nothing in the data! Just point `train.py --base` to the new model, adjust GPU memory settings, verify Ollama template rendering (`render_check.py`), and train. |
| **Different model family** *(e.g. Gemma, Llama, Mistral)* | **Yes — reuse the dataset** | Keep `verified.json` intact; only update `tokens.py` to use the new model's native tool-call template and pass `render_check.py` / `parity.py` against Ollama. |
| **Pipeline changes or targeted accuracy fixes** *(new tools, new prompt rules, adding a second corpus like `thealienist`, or fixing a weak question type)* | **Partially / Expand** | Keep what still matches, or regenerate/append new trajectories for the new tools, corpus, or failure modes. |

Because generating, running the teacher on, and judging those 739 questions was the most expensive data-prep work, keeping `verified.json` in clean canonical JSON means **every future LoRA experiment can reuse it immediately**.

---

## 5. Why Does Training Take So Many Hours?

### How Big Is Our Training Data?
At first glance, the dataset looks tiny—**`verified.json` is only `6.7 MB` on disk!**

| Metric | Exact Value in `train-r1` |
| --- | ---: |
| Dataset file size (`verified.json`) | **6.7 MB** |
| Training questions / turns | **364 questions → 991 assistant turns** |
| Validation questions / turns | **39 questions → 116 assistant turns** |
| Context tokens per training epoch | **3,459,499 tokens** (median **3,101**, max **10,895** tokens/turn) |
| Context tokens per validation pass | **415,314 tokens** (median **3,275**, max **8,946** tokens/turn) |
| Optimizer steps (2 epochs, batch/accum = 8) | **248 steps** (124/epoch) + **5 validation passes** (initial + steps 62, 124, 186, 248) |
| **Total tokens processed over the full run** | **~9.0 million tokens** (`2 × 3.46M` train + `5 × 0.415M` val) |
| Trainable LoRA parameters | **87.3M** (`1.05%` of `8.28B` total parameters) |
| Measured speed on this machine | **~116 s/step** → **~8.5 hours total** |

### Why 6.7 MB Takes ~8.5 Hours (6 Key LLM Training Mechanics)

1. **Multi-turn RAG turns are *long* (3K–11K tokens each):**  
   A normal chat SFT example might be 250 tokens. In our RAG pipeline, *every* assistant turn carries the system prompt, all tool schemas, the prefilled passages, and every prior tool result—averaging **~3,500 tokens per turn** (up to **10,895 tokens**). And in a 3-turn conversation, Turn 1, Turn 2, and Turn 3 each become a separate training sequence with a growing prefix.

2. **Attention scales quadratically with sequence length ($O(L^2)$):**  
   Self-attention compares every token against every earlier token. Doubling sequence length roughly **quadruples** the attention math. Even with **Flash Attention** (which cut our 7,304-token probe from `88.0 s` down to `40.6 s` by keeping intermediates in fast on-chip SRAM), a 7,000-token sequence still requires far more floating-point operations than a short chat prompt.

3. **Training costs ~3×–4× more compute per token than inference:**  
   - **Inference** in Ollama runs a **4-bit quantized** model (`Q4_K_M`, ~5 GB) doing a single **forward pass**.
   - **Training** runs in **16-bit `bfloat16`** (~16.5 GB weights) doing:
     1. **Forward pass** (`1×` compute)
     2. **Backward pass** to compute gradients (`~2×` compute)
     3. **Gradient checkpointing** (`+~1×` forward recompute): to avoid running out of GPU memory on 10K-token sequences, we don't store every layer's activations—we recompute them during backpropagation.

4. **The LoRA Myth — LoRA saves *memory*, not as much *compute*:**  
   We are only updating **1.05% of the parameters** (87.3M out of 8.28B). That gives a *massive* memory win (AdamW optimizer states drop by ~100×, fitting an 8B model + 10K context into ~24 GiB!). **However**, to calculate gradients for the LoRA adapters in Layer 1, backpropagation still has to flow *all the way backward through every frozen matrix in Layers 36 → 1*. So LoRA reduces training wall time by only ~20–30% compared to full fine-tuning, not 99%.

5. **Micro-batch size = 1 (with 8× gradient accumulation):**  
   Because sequences have very different lengths (up to 10.9K tokens) and memory is capped at 60% GPU fraction, `train.py` processes **1 turn at a time** and accumulates gradients across 8 turns before updating weights. This prevents OOM crashes and avoids wasted padding tokens, but leaves some GPU matrix-parallelism on the table compared to huge padded batches.

6. **Local unified-memory APU vs. datacenter HBM GPU:**  
   Your AMD Strix Halo Radeon 8060S (`gfx1151`) has a huge superpower: **~110 GiB of unified RAM**, which lets you locally fine-tune an 8B model at 16K context in `bfloat16` (something a 16 GB or 24 GB desktop GPU cannot even fit without heavy QLoRA/CPU offloading!). The trade-off is **memory bandwidth and raw TFLOPS**: unified LPDDR5X (~256 GB/s) is roughly **10×–15× slower** than a datacenter H100's HBM3 (3,350 GB/s). The exact same 9M-token run would take **~25–40 minutes** on an H100, so **~8.5 hours** on a quiet, cool (56°C) local desktop APU is completely normal and expected.

---

## Quick Mental Model to Remember

> **Pre-training** teaches a model *language and world knowledge*.  
> **RAG** supplies *exact, up-to-date, citable facts* at query time.  
> **Our LoRA distillation** teaches a fast local model *discipline*: stop rambling before tool calls, call the right search tools when evidence is missing, and cite only what the retrieved passages actually say.
