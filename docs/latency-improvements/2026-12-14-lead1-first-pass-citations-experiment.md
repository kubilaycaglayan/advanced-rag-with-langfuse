# Lead 1: first-pass citations experiment

Date: 2026-12-14

## Scope and authorization

The user authorized implementation and experiments, starting with one question and expanding gradually only after a successful test. Whole-dataset testing is deferred until several confirmed improvements can be combined. The user subsequently allowed replacing test questions when another question better tests the change. Correctness may fall by at most 0.1 per question and 0.05 on the expanded set; grounding must also be inspected.

## Candidate

Opt-in `first_pass_citations=true` appends corpus-agnostic answer instructions: produce the shortest complete answer, cite each factual sentence using actual retrieved IDs, and include the same IDs in `passage_ids` when submitting. It does not bypass synthesis, coverage checks, retrieval, or existing submission rules. The released catalog and default behavior are unchanged.

Configuration: `docs/latency-improvements/configs/lead1-first-pass-citations.json`.

The fixed baseline has eight submitted substantive answers with valid-looking passage ID lists but no inline citations, followed by synthesis. This makes first-pass citation compliance a plausible candidate, not a proven improvement.

## Conditions

All runs use `QA.csv` version `2026-12-09T20:35:17.048000+00:00`, pipeline `v2.27`, default refresh cache mode, default evaluators and the dataset's existing answers/qrels. Runs execute sequentially in separate one-off app containers with the repository mounted, Git mounted and safe-directory configured. The live application is not redeployed. Warm server/cache state is not reset; timing comparisons remain subject to run-to-run variation.

## Initial fortune question

Item: `2b47ac9a-3e55-56e4-b0d2-58dbd9bbf6ee`.

| Run | Answer latency | Correctness | Citation support | Model calls | Synthesis calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fixed baseline `950344a03eab176d` | 27.55s | 1.0 | 0.5 | 5 | 0 |
| Candidate `ea7c0e4e0e18a0c9` | 39.77s | 1.0 | 0.5 | 5 | 0 |

Candidate execution: `9bc80bb2-62c4-422a-a0fd-05ede39ede72`.

No speed improvement was observed. The saved baseline did not synthesize this question, making it unsuitable for directly testing duplicate-answer removal. No larger test set was launched from this result.

## Replacement smoke question

“What is the name of Lisbeth Salander's estranged twin sister?” Item: `e02a591d-9ecc-53ff-9885-807890ade4bb`.

The fixed baseline answered this question twice: an uncited submission with two passage IDs followed by a 7.76s synthesis call. Total answer latency was 16.09s, correctness 1.0, citation support 1.0.

| Run | Answer latency | Correctness | Citation support | Model calls | Synthesis calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fresh control `801a548ee1f5ac1c` | 13.12s | 1.0 | 0.5 | 2 | 0 |
| Candidate `26081a1a74191651` | 9.27s | 1.0 | 1.0 | 1 | 0 |

Control execution: `d37df129-ae16-4998-accb-db7977700fe2`. Candidate execution: `e287ae55-7c84-4e76-8a90-86f7b6a1bb36`.

The candidate is 3.85s (29.3%) faster in this pair. It directly submits a brief answer with inline citations from the initial scene probe and index prefill, keeping retrieval active. The fresh control also avoided synthesis, so this pair demonstrates fewer model calls, not measured removal of a synthesis call. A repeat on this same question is required before expanding.

## Code verification

51 focused latency, settings, answer-settings and pipeline tests pass. The generated settings reference was updated for the new option. Released instruction fingerprints remain unchanged. `git diff --check` passes.

## Same-question repeat and decision

| Run | Answer latency | Correctness | Citation support | Model calls | Synthesis calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Repeat control `13e8a00f0a36bd38` | 14.96s | 1.0 | 0.5 | 3 | 1 |
| Repeat candidate `3c9476eabbb34b1e` | 8.00s | 1.0 | 1.0 | 1 | 0 |

Repeat control execution: `475ccbfa-fca6-43cd-ac61-f0fd9f7886ee`. Repeat candidate execution: `daf3ca8d-1b08-4983-9848-f0e13a810809`.

The repeated control submitted an uncited answer with four passage IDs, then used a 2.92s synthesis call. The repeated candidate directly submitted a one-sentence answer with three supporting inline IDs. Both candidate answers identify the sister correctly and cite passages supporting the name and twin relationship. No correctness regression occurred; citation support scored 1.0 in both candidate trials versus 0.5 in both fresh controls.

Across two trials per condition on this question, control latency averaged 14.04s and candidate latency 8.635s: 5.405s (38.5%) lower. Candidate calls averaged 1 versus 2.5 for controls. This is preliminary evidence on one question, not a dataset-wide estimate. The full difference cannot be attributed to synthesis removal: retrieval choices, loop turns, output length and warm-cache effects also changed.

Decision: keep the candidate opt-in; do not enable it by default. The fortune run slowed down, so general benefit is unproven. This stage stops at the repeated replacement smoke test. No expanded-set or whole-dataset run was performed. A next small validation should include another historical missing-citation case and retain the fortune question as a regression check before considering adoption or compounding.

## Expanded validation

The user subsequently authorized expansion. The five-question set retains the twin-sister smoke case, adds the media nickname, former guardian's medical condition, and journalist/partner murders (historical synthesis cases), and retains the fortune question as a regression case. This replaces the suggested generic expanded set under the user's permission to choose questions appropriate to the change. Selection was fixed before starting the expanded runs.

Fresh control and candidate use the same five item IDs, pinned dataset version, evaluators, default refresh mode, retrieval configuration and model settings as above. Control runs first, then candidate; each runner uses `max_concurrency=1`. No implementation changes were made for this expansion. Historical fixed-baseline results remain a separate reference, rather than being mixed into fresh averages.

Control execution: `ed29a6c6-41cc-4f3e-a68b-bc402d30bc2b`; Langfuse run: `0e2f6c538389a175`.


Candidate execution: `047873a0-8030-4cd6-95c3-0855803aa3f8`; Langfuse run: `9dca9cd16e5641f1`. Both runs completed all five questions without item or evaluation failures.

| Question | Fresh control latency | Candidate latency | Candidate correctness (control) | Candidate citation support (control) |
| --- | ---: | ---: | ---: | ---: |
| Media nickname | 19.76s | 10.22s | 0.975 (1.0) | 1.0 (1.0) |
| Guardian's medical condition | 14.98s | 7.13s | 1.0 (1.0) | 1.0 (1.0) |
| Twin sister | 10.41s | 9.03s | 1.0 (1.0) | 0.5 (0.5) |
| Journalist/partner murders | 16.16s | 22.92s | 1.0 (1.0) | 0.5 (0.5) |
| Fortune | 28.27s | 16.11s | 0.975 (1.0) | 0.5 (1.0) |
| **Mean** | **17.916s** | **13.082s** | **0.990 (1.000)** | **0.700 (0.800)** |

Mean latency falls 4.834s (27.0%). Four questions improve; the murder question slows by 6.76s (41.8%). Median latency is 16.16s versus 10.22s. Average model calls fall from 3.2 to 2.4. Two synthesis calls in the fresh control consume 16.291s total (3.2582s per question across the five); the candidate has none. This observed synthesis cost overlaps prompt/generation costs and must not be added to them as a separate saving.

Average prompt-processing time falls from 6.702s to 5.150s; generation from 9.287s to 6.085s. Average generated tokens fall from 440.4 to 295.6. These are observed costs across the calls actually taken, not isolated causal estimates of the prompt's effects.

Against the original fixed baseline on these same five items, mean latency is 19.950s versus 13.082s (34.4% lower), mean correctness is unchanged at 0.990, and mean citation support falls from 0.800 to 0.700. The fresh matched control is the primary comparison; the historical reference has different runtime/cache conditions.

### Correctness and grounding review

Both correctness limits pass relative to fresh control and the fixed reference. The largest per-question correctness decrease is 0.025. The fresh-set mean decrease is 0.010, below the 0.050 limit. Nevertheless, grounding preservation is not established: the fortune citation-support score falls from 1.0 to 0.5.

- Nickname: the candidate gives the correct nickname, literary reference and dislike. The evaluator deducts 0.025 for not explicitly explaining the press origin; the cited passage directly supports the nickname and dislike.
- Guardian: the candidate directly answers stroke and cites the passage describing discovery and hospitalization. It avoids the control synthesis's unnecessary extended history.
- Twin sister: the candidate correctly names Camilla and cites three passages. The grounding judge deducts for lack of explicit evidence for estrangement; this same concern appears in the fresh control. Earlier candidate trials scoring 1.0 do not override this result.
- Murders: the candidate uses additional tools (including true_account and scene search) and adds background about orders, affiliations and the initial suspicion. Its evidence includes dialogue where the speaker says part of the account is guesswork, an accusation against Niedermann, and a passage describing suspicion. Some added background and the assertion that Salander did not commit the murders are not directly established by the passages cited for them. The earlier control cites a later passage more directly confirming Niedermann's role. Correctness 1.0 does not establish adequate claim-level support, and the extra research makes this question slower.
- Fortune: the candidate directly identifies theft from Wennerström, cites the account-owning P.O. box companies, the amount and investment management. The judge's stated concern that administration is not mentioned is questionable: the cited passage explicitly says the companies own accounts administering the stolen fortune. Still, the shorter answer omits acquisition details, including hacking and the specific account locations; the correctness evaluator marks account-location coverage partial. Keep the recorded 0.5 support score rather than overriding it based on this review.

### Retrieval remains active

Every candidate question uses the initial scene probe and index prefill and returns cited evidence. Subsequent retrieval operations (excluding prechecks/prefill, answer submission and synthesis) number 1, 0, 1, 6 and 4 in the table's question order, versus 1, 1, 2, 4 and 9 for controls. The guardian case answers from preloaded evidence; the murder case performs more retrieval yet has weaker direct support than the control. These are trace/tool counts, not counts of actual underlying index accesses; complete index observability is still separate Lead 3 work.

### Expanded decision

The candidate meets the user's numerical correctness guardrails and shows a useful speed improvement on this deliberately selected five-question set. It is **not ready for default adoption or inclusion as a confirmed quality-preserving improvement**: citation support falls overall, one question becomes substantially slower, and the prompts do not consistently prevent unsupported extra claims or missing details. Keep `first_pass_citations` opt-in, retain the existing repair paths, and make no released pipeline changes.

The next candidate should preserve concise first-pass citations while addressing claim-level support and completeness; test that change first on one problematic question before another small expansion. No full `QA.csv` experiment was run. No code changes or additional code-test runs were needed for this expansion; the prior 51 passing checks apply to the unchanged candidate.


## Subsequent full validation

The user then explicitly requested full runs on all four datasets. All 90 questions completed; see `docs/latency-improvements/2026-12-14-lead1-four-datasets-experiment.md` and its item-level JSON artifact. Overall latency improved only 3.8% against the saved baselines, with five questions exceeding the permitted correctness drop. The candidate remains opt-in and is rejected for default adoption.


## User adoption decision

After reviewing the full results, the user explicitly adopted the first-pass citation change and confirmed its inclusion in the final combined version, with the five known regressions retained in the record. This overrides the earlier recommendation not to adopt; it does not change the recorded experimental scores. Keep the option separate while testing remaining candidates independently. Default-pipeline integration is deferred to the final combined stage. The user requested a separate code-and-documentation commit for every adopted change.
