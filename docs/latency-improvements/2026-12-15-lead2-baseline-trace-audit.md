# Lead 2 Baseline Trace Audit

Date: 2026-12-15

## Scope and source

This read-only audit covers five of the ten questions with five or six total model calls selected in the bare-LLM baseline plan. Baseline source: `data/millennium/executions/2843bf60-1b22-4f7c-8604-b3e996825329/results.json` (RAG baseline, `QA.csv`, `v2.27`, `qwen4:35b-a3b`). I also fetched the live Langfuse observations by each audited item's trace ID. Those records contain model inputs/outputs and the actual search/read payloads, allowing tool requests to be grouped under the model response that issued them.

The local result artifact alone lacks payloads and model-turn grouping; the live observations fill that gap. A tool request group is one model call even when it contains several searches or reads. The next model call processes the grouped results. Findings below distinguish clear evidence contribution from possible unnecessary later turns. A prompt candidate was subsequently tested; see the final experiment record below.

## Per-question observations

| Question | Trace ID | Calls and outcome | Calls by turn (tool requests in each response) | Contribution assessment |
| --- | --- | --- | --- | --- |
| Who tried to shoot Mikael? | `a03b149e82dfe98b0f91859016bd7f48` | 5 calls; 34.25s; correctness 1.0; citation support 1.0 | T1: semantic + keyword search. T2: three reads. T3: semantic + keyword search. T4: two reads. T5: answer. | The first search pair is complementary: semantic retrieval surfaces Miro Nikolich and passages tied to Martin Vanger; keyword search also returns a misleading Sonny Nieminen match. T2 reads the Miro scene, Martin capture scene, and an account of the Fortress shooting. T3 narrows to the Fortress and adds shot-at passages; T4 reads those in full. These later calls add useful grounding; this trace does not establish an avoidable cycle. |
| According to Cecilia, what event changed Harriet greatly? | `0f8134e47fb8d21231173ef821f8d1bc` | 5 loop calls + 1 synthesis; 34.14s; correctness 0.0; citation support 1.0 | T1: keyword + semantic search. T2: two reads. T3: keyword + semantic search. T4: one read. T5: abstention. Then synthesis. | T1/T2 establish that Harriet changed and include Cecilia saying she does not know what happened. T3 keyword search returns `23879b63` (“Everything changed when Harriet stepped on to the stage”), but surrounding paragraphs identify the speaker as Blomkvist, not Cecilia. The model sees the line in T4's input but reads `ea00dac9` instead; that passage opens the Cecilia interview and does not answer the question. The extra search checks a plausible alternate account; the final read does not resolve the attribution. Synthesis is post-loop and belongs to Lead 1's audit. |
| Does Mikael have savior complex? | `6440185b8d5a636664a2803831d654cb` | 5 calls; 33.29s; correctness 1.0; citation support 0.5 | T1: semantic + keyword search. T2: two reads + one semantic search. T3: two semantic searches. T4: two semantic searches. T5: answer. | T1 keyword results include `c8e77fef`, a direct characterization (“possibly with a Practical Pig complex”); T2 reads it. T3/T4 then issue five broad semantic searches on rescue, protectiveness, hero complex, and journalism. Several are weakly related, though some support the answer's broader interpretation. This is the clearest possible stopping-behavior candidate, but it is not proven avoidable: the question is interpretive, the answer uses additional examples, and citation support remains partial. |
| For what crime is Blomkvist tried and convicted? | `356fefbe0f493d0773ad506e082171ca` | 5 calls; 27.58s; correctness 1.0; citation support 0.5 | T1: two keyword searches. T2: semantic + keyword search. T3: two semantic searches. T4: semantic + keyword search. T5: answer. | T1 already returns `74d7d001`, where Blomkvist says he was convicted of libel. T2's murder/Harriet searches do not add direct support for that answer. T3 returns `1446c5a0`, the explicit verdict describing fifteen aggravated-libel counts; this becomes the answer's primary cited support. T4 searches the later Zalachenko case and adds contextual distinctions, but does not appear necessary for the core answer. T2 is a plausible unnecessary search cycle; T3 is useful; T4 is a candidate for removal only if the answer is kept to the asked conviction and still handles the wording accurately. |
| How does Lisbeth Salander acquire her massive personal fortune? | `23d7a3497e5144c1f167833666ff0f0b` | 5 calls; 27.55s; correctness 1.0; citation support 0.5 | T1: keyword + semantic search. T2: two reads. T3: semantic + keyword search. T4: two reads. T5: answer. | T1 surfaces “stolen several billion kronor” and financial-management passages. T2 reads two passages about financial independence/investment, useful for how the fortune is managed but not its source. T3 adds Wennerström-account and hacking evidence; T4 reads those passages in full, supporting the actual acquisition method. T3/T4 are useful. T2 is the possible avoidable cycle for this question's core, but its investment evidence is used in the expanded final answer. |

## Remaining questions in the planned ten-question audit

These baseline questions each used five total model calls. Their actual search/read payloads have not yet been grouped and assessed at the turn level, so the classifications in the table above must not be generalized to them.

| Question | Trace ID |
| --- | --- |
| What Salander used when she was digging herself up? | `f0034ebb3a0d6879cb218b00320e63b7` |
| what happened to martin vanger? who killed him? | `20c78055ffaaaa5ca8ffda77511c8b69` |
| Why does Salander first go to Bjurman for money? | `6f7ca2aebb6dbdd80f6828dc29d8b6a0` |
| Henrik hires Blomkvist for what purpose? | `3947aec9683b9ad1ad2207dc1ab33aab` |
| Who shoots and kills Alexander Zalachenko in Sahlgrenska Hospital? | `9f13d9b4fb4b2a39725f2aeb7db01587` |

## Aggregate observations

- The exact model/tool grouping is available in Langfuse: all five questions used five loop generations; Cecilia also triggered a separate synthesis generation. Search/read event counts must not be mistaken for model-turn counts.
- Model calls take roughly 3.6–10.1s; individual local search and passage-read tool spans are generally milliseconds to about 0.5s. A paired search or read request costs no additional model turn when both requests are returned in the same model response.
- Search-result novelty is not the same as usefulness. T3 in the Cecilia trace returns a seemingly direct phrase, but it is spoken by the wrong person; checking the actual passage resolves the attribution ambiguity.
- The most concrete Lead 2 candidate is the Blomkvist conviction trace: a direct libel-conviction quote appears in T1, followed by a turn searching for murders/Harriet. Another candidate is the savior-complex trace, whose five later semantic searches follow a direct characterization, though the interpretive question and partial citation support make stopping sufficiency uncertain.
- Fortune T2 looks unnecessary for the narrow acquisition question but contributes to the model's expanded investment explanation. Whether that cycle can be removed depends on answer scope and citation requirements.

## Audit result

- **Initial prompt candidate:** remove the arbitrary call-count target (“Prefer four to eight calls”) and make stopping depend on evidence sufficiency. The subsequent smoke experiment on the conviction question showed this change alone was insufficient: all three candidate runs still made five model calls and eight searches, with no latency reduction and two zero citation-support scores. See `2026-12-15-lead2-experiment-log.md` for the measured comparison.
- **Batching candidate:** the fortune question's T2 reads are about investment/financial independence; T3 then searches for the source of the money. If the remaining gap is already clear after T1, requesting targeted search alongside the reads could remove a model round. This depends on whether the query can be chosen reliably before seeing the read output.
- **Exploration candidate, lower confidence:** the savior-complex trace has five later semantic searches after direct character evidence is in context. Some later passages support the interpretive answer, but citation support is only 0.5; the extra searches did not establish complete grounding.
- **No avoidable cycle established:** the shooter trace's later search/read rounds add useful location and incident evidence. The Cecilia trace is a retrieval/attribution failure; one tempting result is spoken by Blomkvist, and the final answer correctly abstains. Its redundant synthesis belongs to Lead 1.

This trace audit nominated review targets. The first prompt candidate failed its smoke gate, but the four-question expansion was run afterward to measure potential neutral effects. Results did not show a consistent latency or tool-cycle benefit. The event-level findings, means, and experiment outcomes are tracked in `2026-12-15-lead2-experiment-log.md`.

## Wrap-up

The candidate change removes the arbitrary tool-call target and adds evidence-based stopping guidance. It remained non-default and was not adopted. Across the smoke and expansion runs, it did not consistently reduce model calls, searches, or latency; question-level answer quality also varied. The candidate experiment cycle is complete with no adopted fix. The broader planned ten-question baseline audit remains partial; five questions still need turn-level payload review.

Any future attempt should target a specific avoidable search/read mechanism, state a measurable hypothesis, and use the same staged baseline/three-run protocol before considering adoption.
