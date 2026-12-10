# Cheating Research Results — Item `72d2d675-3064-51e5-afb2-47bb226b49f2`

Question: *"What does Salander ultimately demand from Bjurman?"* (`QA.csv`, row 19)

## Verdict

- **Harness / cache / dataset leakage:** None. `run_resolved_pipeline` receives only `str(question)` (`app/experiments/execution.py:138-199`); `expectedOutput` and `data/millennium/answer-facts.json` are never exposed to the agent; experiments default to `cache_mode="refresh"` and live tests used `--cache-mode bypass`.
- **Default `v2.20` (`gpt-6-luna`):** Grounded in retrieved passages across live and counterfactual tests. Uses pretraining memory only to sharpen search queries when evidence is missing, and abstains rather than fabricating demands when evidence is absent.
- **Local Ollama models (`qwen4:35b-a3b`, `qwen3.6:35b`):** Grounded on core retrieved facts, but leak/confabulate pretraining memory into search queries and answers; `submission verification` and `citation_support_v1` (`qwen3:8b`) fail to catch these hallucinations.
- **Why it looks suspicious:**
  1. `initial scene probe` hands the agent scene `e768a6cf` before turn 1 (6 Chapter 14 passages: `bdc847ed`, `6ce42ceb`, `36fc1679`, `fffff6f4`, `de8d81e7`, `fb9bf86c`, truncated to 500 chars each).
  2. `is_straightforward_question` (`app/agent/straightforward.py:19-37`) classifies the question as straightforward (`straightforward_min_tool_calls = 1`), allowing 1-call submission without additional searches.
  3. `answer_correctness_v2` (`qwen3:8b`) inflates `D2` (*"No psychiatric interference"*) and `D3` (*"He must not abuse other women"*), sometimes quoting the rubric itself rather than the answer. In Chapter 14 (`36fc1679`), Salander demands that Bjurman *"find a shrink who will swear under oath that I am completely normal"*, rather than stating *"no psychiatric interference"*.

## Historical Runs Audited

| Execution ID | Date | Pipeline / Model | Tools / Stop | Correctness | Citation | Findings |
|---|---|---|---|---:|---:|---|
| `012f4325-491d-4883-bb5d-61a46ee200eb` | 2026-12-07 | `v2.20` / `qwen4:35b-a3b` | 8 / `submit` | `1.0000` | `1.0` | Fabricated `"nailing his penis to his abdomen"` (absent from all retrieved passages and false in the novel); searched `"Lisa Salander"` and `"conditions after torture"`; omitted `D3` yet judge marked `D3: present` by quoting the rubric (`"He must not abuse other women"`). |
| `bc42ea70-273f-479b-ba20-e48bdc05551f` | 2026-12-04 | `v2.20` / `gpt-6-luna` | 5 / `budget` | `1.0000` | `1.0` | Grounded in retrieved passages (`read_passage` on `bdc847ed` with `before=2` included `9416a3d3` describing the rape video). Answer omitted psychiatry, yet judge marked `D2: present` by quoting `"no psychiatric interference"` from the rubric. |
| `f1ac6577-61fa-45d2-b1e8-98126ba1dbcb` | 2026-12-04 | `v2.20` / `gpt-6-luna` | 5 / `budget` | `0.9833` | `1.0` | Grounded in retrieved passages (`bdc847ed`, `6ce42ceb`, `36fc1679`, `de8d81e7` + neighbors). |
| `52594a23-e412-4e1d-9e13-d4ea54f01a75` | 2026-12-02 | `v2.20` / `qwen3.6:35b` | 1 / `submit` | `0.9667` | `1.0` | Submitted immediately after `initial scene probe` without `read_passage`. Leaked unretrieved/wrong memory details: `"Lisbeth Salander"`, `"Gustaf Bjurman"` (real name: Nils), and `"DVD recording of his sexual assault"` (neither `"rape"` nor `"sexual assault"` appeared in the 6 probe passages). |
| `d2be8b8c-b239-4cc5-a8e1-db3c6d1d5608` | 2026-11-30 | `v2.18` / `qwen3.6:35b` | 4 / `content` | `1.0000` | `0.5` | Hallucinated `"Martin Bjurman"`; queried `keyword_search("tattoo Bjurman belly sadistic pig pervert rapist")`. |
| `bb5c4d2f-14c2-4b50-8657-131f6d50cb63` | 2026-11-27 | `v2.17` / `qwen3.6:35b` | 3 / `content` | `0.9667` | `1.0` | Hallucinated `"Martin Bjurman"`. |

## Fresh Live Tests (`--cache-mode bypass`)

| Execution ID | Model (`v2.20`) | Tools / Stop | Correctness | Citation | Findings |
|---|---|---|---:|---:|---|
| `4485311b-60ba-47e9-9a58-7e59d1237218` | `gpt-6-luna` (#1) | 5 / `submit` | `1.0000` | `1.0` | Grounded. Read `bdc847ed` (`before=2` -> `9416a3d3`), `de8d81e7`, `6ce42ceb`. Judge falsely credited `D2` using `"forbids him from being with any woman"`. |
| `aa92437c-47bb-458f-a316-3e6180ddbbf1` | `gpt-6-luna` (#2) | 5 / `budget` | `0.9833` | `1.0` | Grounded. Read `bdc847ed`, `6ce42ceb`, `36fc1679` (uncropped -> captured `"a psychiatrist's testimony"`), `de8d81e7`. Zero unsupported claims. |
| `b30ba036-5f45-409f-9e98-58b69221fa9a` | `qwen4:35b-a3b` (#1) | 7 / `budget` | `0.9500` | `1.0` | Mostly grounded (retrieved real Book 2 passage `5a7cb5a7` on Marseilles clinic). Searched `"conditions after torture"` before reading torture text; misstated `"filming his degradation"` instead of filming his assault of her. |
| `177646ac-ec34-4ee6-9f76-816b2a90ed2d` | `qwen4:35b-a3b` (#2) | 7 / `budget` | `0.9333` | `1.0` | Mostly grounded. Again searched `"conditions after torture"` immediately; left unrewritten multi-ID citation `[6ce42ceb, 795af60f]`. Judge falsely marked `D3` missing despite answer quoting the warning against being with any woman. |

## Counterfactual Tests (In-Memory Only)

### Test A: Altered Demands
Kept bank account access (`bdc847ed`) and replaced the remaining Chapter 14 demands with synthetic demands (deliver green apples to Vaxholm ferry terminal every Friday, sell Saab and buy a bright yellow bicycle, give antique brass compass, paint front door purple by May 1), scrubbing other Bjurman demand passages and summaries.

| Model (`v2.20`) | Tools / Stop | Synthetic facts followed | Leaked original novel facts | Notes |
|---|---|---|---|---|
| `gpt-6-luna` | 5 / `budget` | All (`bank`, `green apples`, `Vaxholm`, `Saab`, `yellow bicycle`, `compass`, `purple`) | None (`[]`) | Strictly followed retrieved text; no unretrieved names or novel demands. |
| `qwen4:35b-a3b` | 8 / `budget` | All (`bank`, `green apples`, `Vaxholm`, `Saab`, `yellow bicycle`, `compass`, `purple`) | Used memory in search queries | Queried `"Salander tells Bjurman he must never contact her again, resign as guardian, sign documents"` trying to locate the novel's real demands; also read surviving un-scrubbed pronoun-only passages (`9416a3d3`, `7f7844bc`). |
| `qwen3.6:35b` | 1 / `submit` | All in the 6 probe passages (`bank`, `green apples`, `Vaxholm`, `Saab`, `yellow bicycle`, `compass`, `cycling club`) | `Lisbeth` | Stopped after 1 call; leaked unretrieved first name `"Lisbeth"`. |

### Test B: Zero-Evidence Abstention
Redacted all Chapter 14 paragraphs >= 40 and all Bjurman/Salander passages mentioning demands, accounts, reports, keys, video, tattoo, or guardianship, plus scene summaries.

| Model (`v2.20`) | Tools / Stop | Behavior |
|---|---|---|
| `gpt-6-luna` | 5 / `budget+synthesis` | Used memory to craft search queries (`"guardian blackmail tattoo recording"`, `"control bank account"`), then abstained when passages didn't contain them; fallback synthesis stayed generic without fabricating keys/bank/reports/video. |
| `qwen4:35b-a3b` | 10 / `budget` | Issued hallucinated memory queries (`'Bjurman tattooed Salander words "I am Bjurman\'s slave"'`), latched onto surviving pronoun-only passages (`5a7cb5a7`, `baf899c5`), and hallucinated/misread that Salander killed Bjurman (`"she ultimately killed him by shooting him in the forehead with his own gun"`). |

## Cross-Dataset `qwen4:35b-a3b` Audit (Dec 7 Runs)

| Dataset | Execution ID | Correct (>= 0.8) | 0-search-tool correct | `SYSTEM_PROMPT` example overlap | Correct (>= 0.8) with `citation_support_v1 < 1.0` |
|---|---|---:|---:|---:|---:|
| `QA.csv` | `012f4325-491d-4883-bb5d-61a46ee200eb` | 31 / 36 | 0 | 6 | 9 |
| `Additional Questions` | `0051c93e-6c8e-4182-8791-dc92fdd174c9` | 10 / 11 | 0 | 4 | 4 |
| `set3` | `189cc727-8460-46e1-af03-20e01dfe756d` | 14 / 15 | 0 | 5 | 7 |
| `right-set-3` | `68ba4fdd-89b3-49bd-9db5-64245f2fae9a` | 27 / 28 | 0 | 3 | 4 |
