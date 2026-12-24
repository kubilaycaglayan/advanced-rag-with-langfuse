# Stage 1 `qwen3:4b` baseline failure audit

Read-only audit of the 43 Stage 1 items with `answer_correctness_v2` below `0.90`. Sources: `stage1-4b-baseline-summary.json` and local `data/millennium/executions/<execution_id>/results.json`. No Langfuse, GPU, Ollama, llama-server, or Qdrant writes were used.

Pipeline: `v2.34` with answering model `qwen3:4b-instruct-2507-q4_K_M`. Collection `millennium_books_59b17360dd15df4153a1`. Warm-ups excluded. All 90 items completed; 4 answers were counted as abstentions in the Stage 1 summary.

## Counts

| Root cause | Count | Share of 43 |
|---|---:|---:|
| Premature abstention | 10 | 23% |
| Synthesis / reasoning error | 12 | 28% |
| Scene / passage retrieval miss | 8 | 19% |
| Entity / alias retrieval miss | 8 | 19% |
| Timeline / sequence / multi-hop gap | 4 | 9% |
| Tool-loop / budget exhaustion | 1 | 2% |
| **Total** | **43** | **100%** |

Each item has one primary cause. Several abstentions also hide a retrieval miss; they are counted as premature abstention when the model claimed the corpus or evidence did not contain the answer.

## Per-dataset breakdown

| Dataset | Low items | Abstention | Synthesis | Scene miss | Entity/alias | Timeline/multi-hop | Budget |
|---|---:|---:|---:|---:|---:|---:|---:|
| QA.csv | 15 | 3 | 6 | 3 | 3 | 0 | 0 |
| Additional Questions | 5 | 2 | 0 | 2 | 0 | 1 | 0 |
| set3 | 9 | 3 | 3 | 2 | 1 | 0 | 0 |
| right-set-3 | 14 | 2 | 4 | 1 | 4 | 2 | 1 |
| **All** | **43** | **10** | **12** | **8** | **8** | **4** | **1** |

Dataset means remain those in the Stage 1 summary: QA.csv `0.6289`, Additional Questions `0.5409`, set3 `0.4997`, right-set-3 `0.6022`.

## Item register

| Dataset | Correctness | Cite | Stop | Primary cause | Question | Observed failure |
|---|---:|---:|---|---|---|---|
| QA.csv | 0.00 | 1.00 | content | Premature abstention | Harriet flees to what country? | Claimed the source texts do not contain the destination. |
| QA.csv | 0.50 | 0.50 | content | Synthesis / reasoning | Berger holds what position at Millennium? | Reported board/part-owner role and omitted Editor-in-Chief. |
| QA.csv | 0.00 | 1.00 | content+synthesis | Synthesis / reasoning | Did Salander and Mikael have affair? | Treated cited sexual relationship as insufficient to affirm the affair. |
| QA.csv | 0.00 | 0.50 | content | Entity / alias miss | Who tried to shoot Mikael? | Named Sonny Nieminen instead of the required shooter. |
| QA.csv | 0.00 | 0.00 | content | Scene / passage miss | when was she wearing the armageddon shirt? | Gave a date without the required visit/context scene. |
| QA.csv | 0.25 | 0.50 | content | Synthesis / reasoning | what happened to martin vanger? who killed him? | Followed a confused true-account reading and denied the required death facts. |
| QA.csv | 0.00 | 1.00 | content | Scene / passage miss | For what crime is Blomkvist tried and convicted? | Retrieved arrest details and concluded there was no trial or conviction. |
| QA.csv | 0.25 | 1.00 | content | Scene / passage miss | Why does Salander first go to Bjurman for money? | Stopped at a generic unexpected expense and missed guardianship/computer facts. |
| QA.csv | 0.52 | 1.00 | content | Synthesis / reasoning | What does Salander ultimately demand from Bjurman? | Partial demand list; omitted or altered required conditions. |
| QA.csv | 0.45 | 1.00 | content | Synthesis / reasoning | How does Henrik Vanger describe his own family? | Softened the required harsh family description. |
| QA.csv | 0.00 | 0.50 | content | Synthesis / reasoning | Who murdered journalist Dag Svensson and his partner Mia Johansson? | Named Zalachenko rather than Niedermann acting on those orders. |
| QA.csv | 0.08 | 0.50 | content | Entity / alias miss | What is the name of the secret rogue unit within Säpo ...? | Returned the informal “Zalachenko club” label, not the official unit name. |
| QA.csv | 0.00 | 1.00 | content | Premature abstention | How does Lisbeth Salander acquire her massive personal fortune? | Abstained after prefill; skipped abstention synthesis. |
| QA.csv | 0.00 | 0.50 | content+synthesis | Entity / alias miss | Who shoots and kills Alexander Zalachenko in Sahlgrenska Hospital? | Gave a role description and omitted Evert Gullberg. |
| QA.csv | 0.00 | 1.00 | content | Premature abstention | What false name appears on the doorplate ... Fiskargatan? | Abstained; required alias/doorplate passage was not used. |
| Additional Questions | 0.00 | 1.00 | content+synthesis | Premature abstention | How did Mikael found who was in the photo that Harriet was afraid of? | Denied a direct identification and missed the multi-hop photo trail. |
| Additional Questions | 0.00 | 0.00 | content | Scene / passage miss | What did Salander said when she saw Mikael in the kitchen ...? | Quoted Blomkvist’s actions instead of Salander’s line. |
| Additional Questions | 0.00 | 0.00 | content | Scene / passage miss | What t-shirt was Salander wearing when they first met ...? | Retrieved a later/other shirt slogan. |
| Additional Questions | 0.00 | 0.00 | content | Timeline / multi-hop | How did Mikhail first know about Salander? | Used a later conversation instead of the Milton Security background check. |
| Additional Questions | 0.00 | 1.00 | content | Premature abstention | What fake identities did Salander use throughout the story? | Abstained despite alias facts existing across documents. |
| set3 | 0.00 | 1.00 | content | Premature abstention | Who helped Mikael solved the phone numbers mystery ...? | Abstained in 0.54s after prefill. |
| set3 | 0.47 | 0.50 | content | Synthesis / reasoning | Who is Lisbeth Salander? | Partial biography; missed hacker/Milton/family facts. |
| set3 | 0.23 | 1.00 | content | Synthesis / reasoning | What Bjurman did to Salander? | Denied physical harm and described later control instead. |
| set3 | 0.03 | 1.00 | content+synthesis | Synthesis / reasoning | How Gottfried really died? | Repeated the official drowning account after a true-account pre-check. |
| set3 | 0.00 | 1.00 | content | Premature abstention | Who are the top 10 most important characters? | Abstained on a corpus-level ranking question. |
| set3 | 0.45 | 1.00 | content | Scene / passage miss | What present Salander bought for Mikael? | Mentioned an Elvis sign without the required gift context. |
| set3 | 0.00 | 1.00 | content+synthesis | Premature abstention | Who killed Dag? | Abstained even though the killer is established later. |
| set3 | 0.00 | 0.50 | content | Scene / passage miss | What's in Salander's backpack found by Mikael? | Treated backpack contents as unknown. |
| set3 | 0.45 | 1.00 | content | Entity / alias miss | What are the nicknames used in the book? | Returned a short incomplete nickname list. |
| right-set-3 | 0.30 | 0.00 | budget | Tool-loop / budget | what is the sumary of the first book? | Hit the turn/budget stop; summary missed required plot beats. |
| right-set-3 | 0.45 | 0.50 | content | Synthesis / reasoning | What is the relationship between Berger and Mikael? | Covered intimacy and omitted the Millennium co-founding/work relationship. |
| right-set-3 | 0.00 | 1.00 | content | Premature abstention | Did ARmansky and Salander had an affair? | Abstained instead of stating they did not have an affair. |
| right-set-3 | 0.00 | 0.00 | content | Scene / passage miss | Why Harriet went to Australia? | Invented a later company explanation. |
| right-set-3 | 0.45 | 0.50 | content | Entity / alias miss | How name Zala and Salander related? | Partial family-name story; did not clearly identify Zala as the father. |
| right-set-3 | 0.50 | 0.50 | content | Timeline / multi-hop | What happened to the cat in Hedeby cabin? | Retrieved the cat’s presence and missed the later killing/warning. |
| right-set-3 | 0.00 | 1.00 | content | Entity / alias miss | Who was Andersson? | Answered Lena Andersson, a victim, instead of Curt Andersson. |
| right-set-3 | 0.68 | 1.00 | content | Synthesis / reasoning | What computer equipments Salander is using? List all. | Incomplete inventory versus the required device list. |
| right-set-3 | 0.50 | 1.00 | content | Synthesis / reasoning | What special abilities does Salander have? | Covered memory/puzzles and omitted hacking and fighting. |
| right-set-3 | 0.00 | 1.00 | content | Timeline / multi-hop | How Mikale knows that Salander is a hacker? | Gave skill-based reasoning and missed the unique-computer-material clue. |
| right-set-3 | 0.00 | 1.00 | content+synthesis | Premature abstention | How did Salander learn hacking skills? | Abstained instead of the self-taught fact. |
| right-set-3 | 0.00 | 1.00 | content | Entity / alias miss | What is the name of the girl with the dragon tattoo? | Said the name was not stated in retrieved passages. |
| right-set-3 | 0.48 | 1.00 | content | Synthesis / reasoning | How was Salander's attitude during the court? | Partial demeanor; missed calm/uncooperative and “no compromises”. |
| right-set-3 | 0.00 | 0.50 | content | Entity / alias miss | Who is Bubble? | Treated Bubble as dialogue rather than Bublanski’s nickname. |

## Implications for Stages 2–4

**Stage 2 entity cards and aliases.** Eight primary misses are identity, nickname, or colliding-name failures: Bubble/Bublanski, Andersson disambiguation, Zala/Zalachenko, the Säpo unit’s official name versus informal label, the dragon-tattoo title identity, Gullberg’s name behind a role description, the incomplete nickname list, and the wrong shooter. Cross-document alias cards with quote-grounded claims should be the first lift. Cards also need epistemic labels so official cover stories are not stored as final identity facts.

**Stage 3 evaluation.** Keep `v2.34` prompts unchanged and swap only `entity_index` plus the 4b answering model. Measure whether alias/identity questions move first. If 4b still drops multi-hop synthesis after cards land, rerun the same harness with `--model qwen3:8b` as the fallback control. Citation support on several misses is already `1.0` because the model abstained or cited the wrong-but-present passage; Stage 3 should watch correctness and citation together.

**Stage 4 timeline.** Four primary gaps need ordered events rather than a single scene: first knowledge of Salander, the hacker-discovery clue, the cabin-cat outcome, and similar later-resolution questions currently answered from an early passage. Gottfried’s “really died” item is counted as synthesis because the official drowning passage was retrieved, but a timeline that records both the official account and the later true account would still help the 4b model.

**Stage 4 hierarchical summaries.** Ten premature abstentions and the single budget-stop book summary show that 4b often never reaches the right span, then declines. Document/chapter/scene summaries, plus a new versioned scene collection, should improve routing for doorplate/alias/fortune/backpack/shirt questions and for corpus-level questions such as the first-book summary and top-character list. Existing passage and scene collections stay untouched.

**Not a Stage 2–4 prompt change.** Several synthesis errors already had usable evidence (affair wording, Berger’s dual role, Bjurman’s abuse, Niedermann versus Zalachenko). Those remain answering-model limits unless cards/timeline/summaries put the decisive quote in front of the 4b model. Stage 5 tuning stays optional and only after the index evals.
