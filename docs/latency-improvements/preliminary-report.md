# Preliminary Latency Improvements Report

- **Date:** 2026-12-09
- **Baseline Experiment:** `v2.20-012f4325-491d-4883-bb5d-61a46ee200eb`
- **Execution ID:** `012f4325-491d-4883-bb5d-61a46ee200eb`
- **Langfuse Dataset Run ID:** `c84bd5d6b5bf20ec`

**96.3% of runtime (1,154s / 1,198s, 33.3s avg) is LLM calls**; all retrieval/reranking/pre-checks combined are ~1.2s/question.

Biggest bottlenecks in the traces & code:

1. **Budget hit + `forced answer` KV-cache bust — 241.5s (20.2%, 15/36 items, 16.1s avg)**
   - The agent isn't told when it's on its last turn (`app/agent/execution.py:119-147`), so 42% of items keep searching on turn 5 and trigger a 6th LLM call.
   - `draft_budget_answer` (`app/agent/submission.py:231-238`) passes `tools=None`, which changes Ollama's prompt template at token 0 and **invalidates 100% of the KV cache**, forcing a full ~9.2k–13.4k token re-prefill.
   - *Fix:* Warn the agent on its final turn to call `submit_answer`, or on budget hit either preserve the prompt prefix or use compact `_synthesize` (5.2s avg vs 16.1s).

2. **`submission verification` LLM call — 132.0s (11.0%, 20 calls, 6.6s avg)**
   - `_verify_submission` (`app/agent/submission.py:25-68`) runs an uncached ~5.2k-token `qwen4:35b-a3b` call (3-paragraph windows around every cited + focus passage).
   - **19/20 returned `supported=True`**; the 1 rejection (`QA34`, Mona Lisa) was an abstention, and it missed the real factual error (`QA29`, 9.8s).
   - *Fix:* Drop it, gate it to high-risk/contradiction cases, or run a smaller model with tighter snippets.

3. **In-place `_compact()` busting Ollama's KV cache mid-loop — 8/36 items**
   - `_ollama_chat` (`app/models/agent.py:27-29`) calls `_compact(messages)` (`app/context/conversation.py:10-22`), mutating earlier tool messages in place and causing later turns to spike ~2× (e.g., `QA1` turn 5: 3.6s → 9.4s; `QA2` turn 5: 6.6s → 13.0s).
   - *Fix:* Bound tool payload sizes at append time instead of mutating history, or raise `compaction_chars`.

4. **`min_tool_calls=4` rejecting valid `submit_answer` calls — 6 wasted turns (5 items)**
   - `_tool_submit_answer` (`app/agent/tools/submission.py:43-46`) forces extra turns even when the agent already has the answer (e.g., `QA16`, `QA15` rejected twice, `QA17`, `QA3`, `QA34`).
   - *Fix:* Lower `min_tool_calls` or broaden `is_straightforward_question`.

5. **Redundant `abstention synthesis` calls — 38.1s (3.2%, 7 items, 5.4s avg)**
   - `prepare_final_answer` (`app/agent/submission.py:215-221`) re-runs an LLM call on clean out-of-corpus abstentions (`QA33`, `QA34`, `QA35`) and on `forced answer` drafts missing `[8hex]` citations (`QA1`: 18.9s forced + 10.5s synthesis).
   - *Fix:* Skip synthesis on explicit out-of-corpus `submit_answer` abstentions and fix citation formatting in `forced answer`.

6. **Turn count & prompt growth in `select` — 742.5s (62.0%, 4.22 turns avg, 4.9s/turn)**
   - Prompts start at ~4k tokens (system prompt + 13 tool schemas + prechecks) and grow to 11k–15k across turns. Trimming unused tool schemas/payloads and nudging batched searches reduces turns and prefill.


Following questions can be found on datasets in Langfuse, therefore they have answers and qrels.

#### Smoke test
- How does Lisbeth Salander acquire her massive personal fortune?

#### Expanded test
- How does Lisbeth Salander acquire her massive personal fortune?
- what happened to martin vanger? who killed him?
- Does Mikael have savior complex?
- What does Salander ultimately demand from Bjurman?
- when was she wearing the armageddon shirt?

#### Rules
- Correctness can't regress more than 0.1 for individual question, can't and more than 0.05 for the expanded test set.
- We are looking for latency improvements, and utilization of indexes and other tools in this way as much as possible.