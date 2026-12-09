# Pipeline Investigation Backlog (`v2.21` Luna Follow-Ups)

Tracked follow-up investigation items captured from Langfuse comments on `QA.csv` `v2.21` Luna (`execution_id=9e4f5b91-7a1b-49fc-b4f5-b1dcf1369b59`, Langfuse run `a10d85fe19a66d29`).

> **Important constraint (from user comment):** Any proposed fix must be general (never insert answers or question-specific hints into prompts) and must be validated against **5 picked regression-check questions** in addition to the target item(s) before adoption.

---

## Shared Root-Cause Observation

All three failures happened on **`gpt-6-luna` (`reasoning_effort="none"`)**, whereas **local `qwen4:35b-a3b` on the exact same `v2.21` config scored `1.000` on all three** (`1d0fe355-50e7-44ca-a91d-7809e304e51c`):

| Item | Question | Luna `v2.21` (`9e4f5b91`) | Qwen4 `v2.21` (`1d0fe355`) |
| --- | --- | --- | --- |
| `QA2` | *Who tried to shoot Mikael?* | `corr=0.0`, `5.87s`, `2` tools (`submit`) | `corr=1.0`, `33.70s` (Martin Vanger + Miro Nikolich) |
| `QA27` | *What is the name of the secret rogue unit within Säpo...?* | `corr=0.025`, `5.91s`, `2` tools (`submit`) | `corr=1.0`, `25.80s` (Section for Special Analysis / the Section) |
| `QA29` | *Who shoots and kills Alexander Zalachenko in Sahlgrenska Hospital?* | `corr=0.4667`, `3.50s`, `1` tool (`submit`) | `corr=1.0`, `25.05s` (Evert Gullberg) |

In every case, `gpt-6-luna` (`reasoning_effort="none"`) **stopped early right at the minimum tool-call floor (`1–2` tool calls)**, anchoring on the first snippet from `initial scene probe` or `index_prefill`—even when that snippet was a decoy (`QA2`) or explicitly incomplete/red-herring (`QA27`, `QA29`).

---

## Item 1 — `QA2`: *Who tried to shoot Mikael?*

- **Item ID:** `f59e5c80-b58e-5639-add4-ac587c7a368a`
- **Trace / Obs:** `f83273d67e6bfe6ed36220de81c1b708` / `73ca3fc08dbdef41`
- **User comment:**
  > *Let's investigate this, why the pipeline couldn't find the answer to this question? Try potential fix. if successes without regressing other 5 picked questions, we can adopt the fix, do not cheat do not insert the answer to the prompts*
- **What happened on Luna `v2.21` (`corr=0.0`, `5.87s`):**
  1. `index_prefill` returned `e281a5f8` (which mentions *"Sonny Nieminen... tried to shoot his way out during the shoot-out"* — a decoy passage matching the literal phrase *"tried to shoot"*).
  2. Luna ran `keyword_search('"tried to shoot" Mikael Sonny Nieminen')` (anchoring on the decoy name from prefill) and `read_passage('e281a5f8')`.
  3. At 2 tool calls (`min_tool_calls=2`), Luna immediately submitted *"Sonny Nieminen tried to shoot his way out during the shoot-out."* without checking whether Nieminen aimed at Mikael or searching for Martin Vanger (rifle on Hedeby Island) or Miro Nikolich (sub-machine gun at Samir's Cauldron).
- **Candidate non-cheating hypotheses to test:**
  - Investigate why `e281a5f8` ranked #1 in `index_prefill` BM25 ahead of Martin Vanger / Miro Nikolich shooting-at-Mikael passages (e.g., query term weighting or BM25 vs semantic ordering in `index_prefill`).
  - Check whether `true_account` / `semantic_search` queries or a slightly less aggressive early-submit behavior on `gpt-6-luna` (`reasoning_effort="none"`) prevents anchoring on the first literal-phrase decoy.

---

## Item 2 — `QA27`: *What is the name of the secret rogue unit within Säpo responsible for protecting Zalachenko and persecuting Lisbeth?*

- **Item ID:** `e23fcfc0-fc13-5abc-b7d3-9d91ae09cc49`
- **Trace / Obs:** `ea9fe69a1a4b96cabb0724a5f12e1e2d` / `bca016d6688f83f6`
- **User comment:**
  > *Don't we have answer to this in entity cards or in one of the indexes?*
- **Index & Entity-Card Audit Finding — YES, it is present in both:**
  - **Active entity cards** (`data/millennium/entity-cards/millennium_books_6ceed065d4141e932cac_entities_068793a427c6.json`):
    - Card `säpo`: mentions *"A faction within Säpo supported Alexander Zalachenko"* and references *"Section for Special Analysis"* in its body (`7` cards mention `"special analysis"`, `30` mention `"the section"`).
    - Card `section`: *"the Section (organization, company). daily parlance name for Section for Special Analysis... In daily parlance, the Section for Special Analysis was called the Section."*
    - Card `special analysis`: *"Special Analysis (organization). name given to division by Gullberg. Gullberg renamed the Special Section to Special Analysis."*
  - **Passage index:** `ca11f447`, `49d8cb3a`, and `61416c57` explicitly name **"the Section for Special Analysis" (SSA) / "the Section"** (this is how Qwen4 `v2.21` found it and scored `1.000`).
- **Why Luna `v2.21` missed it (`corr=0.025`, `5.91s`):**
  1. `index_prefill` surfaced `ea3ebdda` (*"a criminal unit operating within the Security Police"* — Blomkvist's book summary wording, which doesn't repeat the name *"Section"*).
  2. Luna ran `keyword_search('"Zalachenko club" unit name secret rogue Säpo')` (over-constrained query with quoted `"Zalachenko club"` + `"rogue"`), read `ea3ebdda`, and immediately submitted *"they do not give it a formal name"* at 2 tool calls—never calling `entity_card("Säpo")` or searching broader terms like `Säpo unit name` / `Section`.
- **Candidate non-cheating hypotheses to test:**
  - Check why `index_prefill`'s entity-card lookup didn't surface the `"Section for Special Analysis"` fact from the `säpo` card (e.g., card selection cap of 2 matching entities prioritizing `Lisbeth` + `Zalachenko` over `Säpo`, or snippet truncation cutting off the relevant sentence in `säpo`'s card).
  - Add a general negative-claim guard on `submit_answer`: when an agent submits a *"not named / do not give a formal name / not stated in this passage"* answer before exhausting its turn budget (e.g. turns `< max_turns` and tool calls `<= 2`), nudge it once to broaden its search or check `entity_card` / `semantic_search` before concluding the corpus lacks the name.

---

## Item 3 — `QA29`: *Who shoots and kills Alexander Zalachenko in Sahlgrenska Hospital?*

- **Item ID:** `ad6aba37-9261-56da-bf3b-713f0cf07851`
- **Trace / Obs:** `78fd2761abd76b1adcbb46439eb3b486` / `2747db07af8d2c67`
- **User comment:**
  > *Let's investigate why the agent couldn't answer this.*
- **What happened on Luna `v2.21` (`corr=0.4667`, `3.50s`):**
  1. `initial scene probe` returned `b092d0c0` (the cover-story passage where the shooter is only described as *"an elderly man who arrived with flowers"*).
  2. Because `"Who shoots and kills..."` matched `straightforward_min_tool_calls=1`, Luna called **only 1 tool** (`read_passage('b092d0c0')`) and immediately submitted *"The shooter is not named in this passage; he is described as an elderly man who arrived with flowers..."*—never running a single `keyword_search`, `semantic_search`, or `true_account` call to uncover **Evert Gullberg**.
  3. By contrast, Qwen4 `v2.21` ran `keyword_search('Zalachenko shot killed shooter murderer')` → `semantic_search` → `read_passage('2ea5fb3b')` → `keyword_search('Gullberg shot Zalachenko')` → `read_passage('15676af4')` and scored `1.000`.
- **Candidate non-cheating hypotheses to test:**
  - Same general **premature negative-claim / "not named in this passage" guard** as `QA27`: rejecting an early `submit_answer` that says *"not named in this passage"* when `turns < max_turns` directly addresses both `QA27` and `QA29` with a single clean, non-cheating rule.
  - Check whether `true_account` pre-check (which runs on death/crime cues) or `straightforward_min_tool_calls=1` should avoid allowing 1-call submission on killing/murder mystery questions where a passage reports an unidentified perpetrator.
