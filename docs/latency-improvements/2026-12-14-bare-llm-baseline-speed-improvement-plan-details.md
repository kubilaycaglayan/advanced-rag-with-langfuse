# Bare LLM speed improvement plan — research details

Date: 2026-12-14

Parent plan: `docs/latency-improvements/2026-12-14-bare-llm-baseline-speed-improvement-plan.md`.

## Phase and objective

We are researching and evaluating leads. Collect enough evidence to choose worthwhile changes before starting implementation or new improvement experiments. Writing research notes is authorized; pipeline implementation remains deferred.

Our RAG baseline is Langfuse run `950344a03eab176d`, execution `2843bf60-1b22-4f7c-8604-b3e996825329`: `v2.27`, 36 `QA.csv` questions, average answer latency **18.07s**, mean correctness **0.9567**. The bare LLM reference is run `16eb9d150074b27d`, averaging **2.90s**, our theoretical speed limit. Reduce the approximately **15.17s** gap while preserving answer quality and grounding.

## Terminology

- **Model call:** one request to the LLM server, which generates a response. A response may contain tool requests or an answer.
- **Turn:** a step in the main agent loop involving a model call. Synthesis and other calls outside the loop add to total model calls without being additional loop turns.
- **Tool execution:** application code runs the requested search or passage read. These retrieval operations are not themselves answering-model calls.
- **Synthesis call:** a separate model request to write an answer from the question and selected evidence, without tools. It can run after the agent has already produced an answer.
- Counts here concern the answering pipeline, not the evaluator calls used to score its output.

## Lead 1: Answers generated again during final synthesis

**Status: confirmed behavior; potential optimization, not yet a validated change.**

### Evidence source and method

Read the matching execution's `result_json` in `data/millennium/experiments.sqlite3` using a read-only connection. Compared:

- `output.agent_trace` entries for `submit_answer`, including the submitted answer text;
- `output.agent_usage.call_details` entries with purpose `answer synthesis` and their `total_ms`;
- `output.agent_stopped` and final `output.answer`.

Also inspected `prepare_final_answer` and `_synthesize` in `app/agent/submission.py`, together with synthesis-skip helpers in `app/agent/latency.py`.

### Confirmed findings

The run contains **12 synthesis calls**, consuming **75.88s** in total: **6.32s per synthesis call**, or **2.11s per question** averaged across all 36 questions.

| Observed outcome | Questions | Interpretation |
| --- | ---: | --- |
| `submit+synthesis` | 9 | The agent submitted an answer and synthesis replaced it. Both versions are available in the stored record. |
| `content+synthesis` | 1 | Synthesis replaced an answer from the plain-text path. The initial text was not exposed by this submitted-answer comparison. |
| `submit`, despite a recorded synthesis call | 2 | Synthesis ran, but the final answer retained the submitted abstention. The stop label alone understates synthesis activity. |

The nine replaced submissions establish that generating an answer twice actually happened. They do not establish that every second answer was unnecessary or that all synthesis time is safely removable.

### Concrete examples

| Question | First submitted answer | Final synthesis output | Added model-server time |
| --- | --- | --- | ---: |
| What is the name of Lisbeth Salander's estranged twin sister? | “Lisbeth Salander's estranged twin sister's name is Camilla.” | Repeated Camilla, added citations and multiple paragraphs about the sisters' history, appearance, and estrangement. | **7.76s** |
| What media nickname is given to Mikael Blomkvist that he intensely dislikes? | Identified “Kalle Blomkvist,” explained its literary reference, and said he detested it. | Repeated the name and explanation, added citations and a longer account of its origin and use. | **7.55s** |
| What Salander used when she was digging herself up? | Described her right hand and cigarette case as a scoop. | Repeated those facts with citations, adding a root or stick and further physical details. | **6.93s** |

These first submissions lacked inline citations. The finalization condition can therefore trigger a full synthesis despite an already substantive answer. The quoted examples are observations from experiment outputs, not proposed prompt content.

### Complete synthesis inventory

Times are recorded model-server durations, rounded to two decimals. Each listed question had one synthesis call.

| Question | Final stop label | Synthesis time |
| --- | --- | ---: |
| What Salander used when she was digging herself up? | `submit+synthesis` | 6.93s |
| According to Cecilia, what event changed Harriet greatly? | `content+synthesis` | 6.38s |
| What is armageddon? | `submit+synthesis` | 3.72s |
| What media nickname is given to Mikael Blomkvist that he intensely dislikes? | `submit+synthesis` | 7.55s |
| What medical condition leaves Lisbeth Salander's former guardian, Holger Palmgren, hospitalized? | `submit+synthesis` | 7.26s |
| What is the name of Lisbeth Salander's estranged twin sister? | `submit+synthesis` | 7.76s |
| Who murdered journalist Dag Svensson and his partner Mia Johansson? | `submit+synthesis` | 10.33s |
| What academic mathematics book does Lisbeth Salander carry around and memorize? | `submit+synthesis` | 6.17s |
| Why did Amazon women allegedly cut off one of their breasts, and where did they live? | `submit+synthesis` | 8.13s |
| What causes a total solar eclipse? | `submit` | 3.31s |
| What is the standard chemical formula for table salt? | `submit` | 1.65s |
| What was the nickname of Mikael? | `submit+synthesis` | 6.70s |

### Relevant code behavior

`prepare_final_answer` can invoke synthesis for sequence-coverage repair. Separately, when evidence exists, it can invoke synthesis if the answer has no passage IDs, looks like an abstention, or lacks inline citations, unless the skip helper exempts it.

`_synthesize` sends the question and selected evidence through a separate model request without tools. It returns a replacement only when its response contains content and recognized evidence citations. Otherwise, the original answer can remain despite the cost of the call.

This explains why counting only `+synthesis` stop labels misses some calls. Further trace inspection is needed to establish the exact trigger and rejection reason for every item.

### Quality observations requiring evaluation

Synthesis is not merely citation formatting: it can expand or alter claims.

For the Dag Svensson/Mia Johansson question, the submitted answer directly identified Ronald Niedermann. The synthesized answer opened by identifying Zalachenko, then later distinguished ordering the murders from physically committing them. This is a concrete semantic change and potential ambiguity introduced by rewriting; the first and final versions have not been separately scored in this research pass.

For the twin-sister question, a one-sentence answer became several paragraphs. The additional generation cost and extra claims are visible, but we have not yet evaluated the quality effect of retaining only the initial answer with adequate citations.

### Next research questions

1. For each call, was the trigger missing citations, missing IDs, abstention detection, or coverage repair? Could multiple conditions apply?
2. Did the initial submission already supply valid supporting passage IDs, even when its answer text lacked inline citations?
3. Which synthesis calls added necessary facts or corrected errors, and which primarily added citations or unrequested detail?
4. Why did the two retained abstentions still incur synthesis, and what did those synthesis responses contain?
5. Can the main answer-generation step reliably produce the required citation format, avoiding repair without another model turn?
6. Would any deterministic citation handling preserve claim-level support? Valid passage IDs alone are not proof that every sentence is supported.
7. How much of synthesis cost is prompt processing versus output generation, and how much answer expansion does it introduce?

### Candidate directions, not implementation decisions

- Improve first-pass answer/citation compliance so the pipeline does not need to generate the answer again.
- Distinguish formatting defects from factual or coverage defects before selecting an expensive repair path.
- Investigate unnecessary synthesis of explicit abstentions.
- Limit unnecessary expansion while preserving required facts and grounding.

Do not simply disable synthesis based on these examples. First establish which repairs are valuable, then select a generalizable candidate and validate it against the fixed baseline when experimentation is authorized. Pipeline prompts must remain corpus-agnostic.

## Lead 2: Avoidable search/read cycles and model turns

**Status: partial trace audit and staged candidate experiment complete; no fix adopted. The planned ten-question baseline audit is only half complete.**

After auditing synthesis, inspect the ten questions using five or six total model calls. Those totals include synthesis, so separate loop turns from post-loop calls before attributing latency to tool use. The current trace audit documents five of these ten; the other five are listed in `2026-12-15-lead2-baseline-trace-audit.md` and remain unaudited at the payload/turn level.

A search or passage read may execute in milliseconds, while the model call that chooses it and the later call that processes its result cost seconds. The opportunity is to avoid unnecessary model→tool→model cycles, not merely to accelerate the retrieval operation itself. A tool call is not automatically an additional model call: multiple tool requests may occur within one model response.

### What to establish

For each tool call, compare the evidence available to the model immediately before the call with the text returned afterward. Inspect the actual snippets and tool payloads, not just whether the passage ID was already retrieved. A repeated ID can still expose essential previously unseen text.

| Pattern | Research question |
| --- | --- |
| Reading a passage already retrieved | Did the read expose necessary text missing from the snippet? |
| Repeated or similar searches | Did they discover new supporting evidence or resolve an ambiguity? |
| Multiple separate passage reads | Were the reads necessary, and could the required passages have been returned or requested together? |
| Searching after apparently sufficient evidence | What remained unresolved, or what instruction or minimum-tool requirement prevented answering? |

### How findings inform possible changes

| Finding | Potential response to investigate |
| --- | --- |
| A passage read exposes necessary text missing from the snippet | Preserve access to that text. Investigate better snippets or fuller passages in the initial search result. |
| A passage read repeats text already available | Identify why the model requested it and how the redundant read could be avoided. |
| A repeated search finds essential new evidence | Preserve the search, or investigate whether an earlier retrieval step could surface that evidence. |
| A repeated search adds nothing useful | Investigate query repetition and stopping behavior. |
| Several passage reads are all necessary | Investigate returning or requesting them together to reduce model turns. |
| Sufficient evidence is available, but the agent continues searching | Inspect stopping instructions and minimum-tool requirements, while checking for unresolved parts of the question. |

Useful tool calls may be moved earlier or combined; calls with no useful contribution may be removable. These are hypotheses, not automatic implementation decisions. Evidence sufficiency must include the complete question, relevant ambiguity, and citation support—not merely the presence of a plausible answer.

### Evaluation considerations

- Record what each call contributed, its execution time, and the surrounding model-call cost.
- Identify whether a proposed change actually removes a model turn or only a cheap tool operation.
- Account for tradeoffs: fuller initial payloads can increase prompt-processing time, and combining reads can fetch unnecessary evidence.
- Avoid treating historical per-call durations as guaranteed savings; changed context can alter later model behavior and timing.
- Validate any eventual candidate against correctness and grounding before adoption, when experimentation is authorized.

## Lead 3: Index observability, then index quality evaluation

This lead has two steps. First establish observability of index usage and contribution. Then use that evidence to challenge index coverage, granularity, semantic retrieval, ranking, and speed. These are research requirements; implementation remains deferred.

### Step 1: Observe every index access

Count actual index accesses, including accesses inside prechecks, prefill, and tools. A tool may access multiple indexes; tool-call counts alone do not establish index usage.

For each access, retain the following information so individual events can be inspected and aggregated:

| Field | Meaning |
| --- | --- |
| Question/run identity | Associate the event with its question and experiment. |
| Index identity | Which index and artifact/collection were accessed. |
| Pipeline position | The stage, model turn where applicable, and tool-call ordinal that caused the access—for example, the first or fifth tool call. Pre-loop accesses should retain their actual stage rather than an invented tool-call ordinal. |
| Request start offset | Seconds elapsed since question processing began when the index request started. |
| Response end offset | Seconds elapsed since question processing began when the index response returned. |
| Inner latency | Request-to-response duration for that index access. |
| Returned evidence | Passage IDs returned, with provenance sufficient to associate scene/entity results with their supporting passages. |
| Final citation overlap | Which returned passages were cited by the final answer. |
| First-seen status | Whether each returned passage was introduced by this access or had already been returned by an earlier access for this question. |
| Correctness score | The final answer's correctness score, when available. |
| Usefulness classification | Apply the agreed rule below after the final answer and score are available. |

Example timing: request at **+4.2s**, response at **+4.5s**, inner latency **0.3s**. The elapsed offsets show when evidence became available during answering; inner latency measures how long the index took to return results.

### Agreed usefulness rule

**A useful index access returns at least one passage cited by the final answer, and that answer's correctness score is strictly greater than 0.5.**

This is an operational measure of contribution to a sufficiently correct final answer. It does not establish claim-level citation support or capture every indirect benefit, such as evidence that helped formulate a later search but was not cited.

Track novelty at passage level, relative to all earlier index accesses for the same question, including accesses to other indexes. Repeated returns of the same cited passage must be distinguishable from its first introduction.

| Classification | Definition |
| --- | --- |
| Useful, introduces new cited evidence | Meets the usefulness rule and introduces at least one finally cited passage for the first time. |
| Useful, repeats cited evidence only | Meets the usefulness rule, but all finally cited passages returned by this access had already been seen. |
| Not useful under the agreed rule | The answer is scored and the access fails the citation-overlap requirement or the score is at most 0.5. |
| Unscored/pending | The final correctness score is unavailable; keep separate from failures. |

An access can return both new and repeated passages. Preserve those passage-level flags even when its access-level classification is “introduces new cited evidence.” A repeated access may still expose necessary additional text; repetition alone does not prove it was avoidable.

### Desired summaries

For each index, show total accesses and the useful/not-useful breakdown, with unscored accesses reported separately. Within useful accesses, distinguish introduction of new cited evidence from repetition. Retain breakdowns by pipeline stage, tool-call position, elapsed request/response offsets, and inner latency.

These views should reveal which indexes contribute, when useful evidence first arrives, and where accesses repeat evidence already available. Index access totals must remain distinguishable from the number of questions using an index.

### Step 2: Challenge index quality using the observations

Trace audited questions through **source → indexed representation → retrieval rank → tool payload → final answer**.

| Dimension | Research question |
| --- | --- |
| Coverage | Does the source contain the answer, was the text indexed, and did derived summaries/entity facts preserve it? |
| Granularity | Are retrieved units precise enough to find the fact and complete enough to retain names, relationships, and context? |
| Semantic retrieval | Can natural paraphrases retrieve supporting evidence without requiring the source's exact wording? |
| Relationships and sequence | Can retrieval connect people, actions, causes, and chronology across passages? |
| Ranking | Does sufficient evidence arrive near the top, ahead of superficial matches? |
| Speed | What costs come from lookup, embedding, reranking, and loading results, under comparable cold/warm conditions? |
| Evidence delivery | Is decisive text shown to the model, or omitted/truncated so another read is necessary? |

Verify which artifacts the fixed RAG baseline actually used before drawing conclusions from available or experimental index inventories. Distinguish absent source evidence, indexing omissions, retrieval/ranking failures, payload omissions, and agent reasoning failures. Assess across question sets without introducing question-specific indexes or answers into pipeline prompts.

## Lead 4: Prompt and generated-token costs per model call

**Status: research lead; no implementation selected.**

Even necessary model calls may process excessive context or generate unnecessary text. The fixed RAG baseline averages **6.65s of prompt processing** and **9.92s of token generation** per question across its model calls. These are total costs, not estimates of removable overhead, and overlap the costs investigated in the other leads.

After identifying necessary calls and evidence, establish how much model work each necessary call requires.

| Investigation | What to establish |
| --- | --- |
| System prompt and tool schemas | How much fixed context each request carries and which instructions/schema details are necessary for reliable behavior. |
| Accumulated tool results | How irrelevant, repeated, or oversized payloads contribute to context growth and later-call latency. |
| KV-cache reuse | Where previous context is reused and where changes to prompts, schemas, or earlier messages force processing again. |
| Tool arguments | Whether verbose queries or arguments add generation cost without improving retrieval or tool execution. |
| Final answers | Whether unrequested detail adds generation time without improving correctness, completeness, or grounding. |

### Research approach

Inspect per-call prompt/output token counts and prompt-processing/generation durations, grouped by purpose and loop position. Compare fast and slow questions and separate initial prompt cost from later context growth. Inspect the actual request content where available to attribute size to instructions, schemas, evidence payloads, conversation history, and generated text.

Do not infer actual processed tokens or cache hits from total prompt-token counts alone. In particular, Ollama's recorded `cached_prompt_tokens=0` does not establish absence of KV-cache reuse. Use available timing and request-prefix evidence, documenting measurement limits.

### Candidate directions to evaluate later

- Reduce unnecessary fixed instructions or schema verbosity while preserving tool selection and answer requirements.
- Bound or better select tool payloads so necessary evidence arrives without excessive surrounding text.
- Preserve stable prompt prefixes and avoid unnecessary mutation of earlier messages.
- Keep tool arguments and answers concise while retaining the facts, citations, and qualifications needed for correctness.

Each direction has tradeoffs: less context can require extra searches, shorter answers can omit required facts, and compacting history can disrupt cache reuse. Evaluate total answer latency and quality rather than token reduction alone. Any prompt changes must remain corpus-agnostic.

## Remaining leads from the parent plan

The parent plan's main investigation directions are now captured in Leads 1–4: synthesis, search/read cycles, index observability and quality, and per-call prompt/generation costs. Prompt growth and output-token costs are covered by Lead 4 rather than remaining as an undefined lead.

The following cross-cutting work remains before selecting implementation candidates:

| Work | Expected outcome |
| --- | --- |
| Complete the baseline audit | Confirm model settings, cache conditions, timing boundaries, and the UI versus stored-answer latency difference. |
| Complete evidence collection for each lead | Identify specific avoidable work, its measured cost, and the quality contribution it currently provides. Lead 3's observability implementation is future work; its requirements are documented above. |
| Combine findings without double-counting | Attribute shared costs correctly: synthesis tokens, retrieval-driven turns, and prompt growth can describe the same elapsed time. Different question groups do not isolate the marginal cost of an extra call. |
| Rank concrete candidates | Compare expected latency benefit, confidence, quality risk, and implementation effort. Historical costs are not guaranteed savings. |
| Prepare controlled validation | Define targeted and regression checks against the fixed RAG baseline, followed by broader evaluation as appropriate when experiments are authorized. |

Continue research and evaluation until there is enough evidence to choose concrete improvements. Implementation remains deferred. Track eventual progress using absolute latency, quality and grounding, and the remaining gap to the 2.90s bare LLM theoretical speed limit.

No implementation changes or new experiment runs were performed for these notes.

## Implementation Rules

When you are testing a change, initially test it on one single question. If it succeeds, you can expand the test to more questions gradually. Defer testing on the whole dataset. When you have several improvement-confirmed changes, you can compound and test them on the whole QA.csv dataset. This is to use time efficiently.
Following questions can be found on datasets in Langfuse, therefore they have answers and qrels.
If the question in the smoke test is not appropriate to conduct the controlled experiment to test a specific change, you can change that question with a proper one. Same for the expanded test questions.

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
