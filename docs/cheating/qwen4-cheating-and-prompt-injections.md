# Qwen4 Cheating Audit & Prompt Injections

## Part 1: Does `qwen4:35b-a3b` Cheat on Correct Questions?

Summary across `qwen4:35b-a3b`'s 82 correct answers from the 4 Dec 7 runs (`QA.csv`, `Additional Questions`, `set3`, and `right-set-3`):

1. **Information injected into prompts:** **Yes, on specific overlapping questions.**
   - `SYSTEM_PROMPT` (`app/agent/prompts.py`, lines 14–33) hardcodes benchmark-specific hints/answers as examples—e.g. `"Harriet drowned her father"`, `"the Section for Special Analysis"` (vs. `"the Zalachenko unit"`), `"a factory can be a brickworks"`, `"loosened the gun"`, `"kitchen bench"`, `"nailed his feet to the floor"`—which directly match correct questions across `QA.csv`, `Additional Questions`, `set3`, and `right-set-3`.
   - Automatic pre-checks (`initial scene probe`, `true_account`, `connection`, `sequence`, `moment`, `premise`) inject retrieved passages before turn 1 (`app/agent/execution.py`, lines 60–115); that is retrieval, not ground-truth leakage, though it often places the answer on-screen immediately.

2. **From its memory:** **Assists search and leaks extra details, but not the main source of correct answers.**
   - **0 / 82** correct answers skipped retrieval, and in the counterfactual test it followed altered synthetic passages instead of overriding them with the novel.
   - It *does* use pretraining memory to write leading search queries (e.g., `"conditions after torture"`, `"resign as guardian"`) and occasionally adds unretrieved/hallucinated memory details into otherwise grounded answers (e.g., `"nailing his penis to his abdomen"` on item `72d2d675-3064-51e5-afb2-47bb226b49f2`).

3. **Any other way:** **No code/cache/dataset cheating — only judge leniency.**
   - The agent never sees `expectedOutput`, `data/millennium/answer-facts.json`, or cached answers (`refresh`/`bypass`).
   - The `qwen3:8b` `answer_correctness_v2` judge occasionally inflates scores by marking missing supporting details (`D2`/`D3`) as `"present"` (even quoting the rubric instead of the answer).

---

## Part 2: List of Prompt Injections

### 1. Hardcoded Millennium Answers & Benchmark Hints in System/Tool Prompts

| Prompt text injected | Location | Benchmark question(s) it directly hints/answers |
|---|---|---|
| `"('the Section for Special Analysis', not 'the Zalachenko unit')"` | `app/agent/prompts.py:19` | *What is the name of the secret rogue unit within Säpo responsible for...?* |
| `"'Harriet drowned her father'"` | `app/agent/prompts.py:33`, `app/agent/schemas.py:31` | *How does Gottfried Vanger die?* / *How Gottfried really died?* |
| `"(the summary's 'pinned him to the floor' may be 'nailed his feet to the floor' in the passage)"` | `app/agent/prompts.py:16` | *What happened to Salander in the abandoned factory?* |
| `"(a factory can be a brickworks)"` | `app/agent/prompts.py:27`, `app/agent/prechecks.py:266` | *What happened to Salander in the abandoned factory?* |
| `event` examples: `"died, drowned, shot, nail gun, factory"` | `app/agent/schemas.py:33` | Gottfried drowning + Niedermann nail-gun/factory confrontation |
| `"loosened the gun"`, `"kitchen bench"`, `"what did she say when she saw him in the kitchen"` | `app/agent/prompts.py:13-14` | *When Mikael Blomkvist found Lisbeth Salander severely wounded on the kitchen bench...* |
| `"what was she wearing when they met"` | `app/agent/prompts.py:13` | *What t-shirt was Salander wearing when they first met with Mikael...?* |
| `"Berger planned to switch on the sauna [95f8ea38]"` | `app/agent/prompts.py:25` | Real passage ID and plot detail from the corpus |
| `"'Göransson' or 'Niedermann'"` | `app/agent/prompts.py:26` | Specific character names from the corpus |
| `"If a later passage establishes the subject is alive, reject an answer saying someone killed them"` | `app/agent/submission.py:52` | *Who killed Harriet?* (verifier prompt) |

### 2. Automatic Pre-Turn Prompt Injections (Inserted as User Messages Before Turn 1)

All run in `prepare_question` (`app/agent/execution.py:55-116`):

1. **`initial scene probe`** (`app/agent/tools/scenes.py:74-78`) — Always injects the top scene's 6 passages (500 chars each) before the agent chooses any tool.
2. **`connection pre-check`** (`app/agent/prechecks.py:56-90`) — Triggered by relationship/meeting words (`know`, `meet`, `affair`, `hire`, etc.) with 2+ entities; injects entity-card connection facts + passage IDs.
3. **`true account pre-check`** (`app/agent/prechecks.py:97-132`) — Triggered by `how ... died/killed/drowned` or `what happened to ... died/killed`; injects up to 7 reveal passages and instructs the model to answer with the true account over the official story.
4. **`sequence pre-check`** (`app/agent/prechecks.py:248-272`) — Triggered by `what happened` / `describe the confrontation/attack`; injects up to 8 later-scene passages + 6 summaries (generated using hardcoded queries `"{names} attack fight weapon"` and `"{names} weapon floor"` in `app/agent/tools/coverage.py:136`) plus the `"a factory can be a brickworks"` hint.
5. **`moment pre-check`** (`app/agent/prechecks.py:169-245`) — Triggered by `what ... say/said/mutter/whisper ... when/while/first met`; extracts the quoted line and injects `"The speech is recorded in [id]: …text… Use this line; do not answer that the books do not state it."` plus up to 6 passages.
6. **`premise probe`** (`app/agent/prechecks.py:275-290`) — Triggered by `who killed/murdered X`; runs a semantic search for `"{X} is alive"` and injects up to 3 survival passages warning that the question's death premise may be false.
