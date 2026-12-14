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

**Status: investigation direction agreed; individual tool-call classifications are not yet established.**

After auditing synthesis, inspect the ten questions using five or six total model calls. Those totals include synthesis, so separate loop turns from post-loop calls before attributing latency to tool use.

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

## Remaining leads from the parent plan

Investigate prompt growth and output-token costs alongside call counts. Different question groups do not isolate the marginal cost of an extra call. Continue research and evaluation until there is enough evidence to select concrete improvements; implementation remains deferred.

No implementation changes or new experiment runs were performed for these notes.
