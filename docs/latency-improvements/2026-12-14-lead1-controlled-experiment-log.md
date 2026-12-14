# Lead 1: remaining controlled experiments

## Item 1 — repair selection audit

Completed in `2026-12-14-lead1-trigger-audit.md`. No independent change justified: all actionable cases fall into the abstention and citation-only experiments below. No model experiment or latency improvement claimed for an audit.

## Item 2 — prefilled abstention skip

Hypothesis, before implementation: the old skip requires two counted loop tool calls, even when initial scene retrieval and index prefill have already completed. Accepting an explicit no-ID abstention after those completed retrieval stages can avoid an otherwise discarded synthesis call. Retain the existing question-term evidence guard; do not bypass coverage or evidence-bearing answers.

Candidate option: `skip_prefilled_abstention_synthesis=true`, independent of `first_pass_citations`.

Smoke question: “What causes a total solar eclipse?”, QA.csv item `b02fc4c3-53b3-5c8d-9e75-ee6c717bb165`, pinned version `2026-12-09T20:35:17.048000+00:00`. Existing expected behavior is to abstain because the source does not answer the question. Fixed baseline: correctness 1.0, one loop tool call, 3.3126s discarded synthesis cost. A fresh unchanged control and candidate will be run sequentially before selecting the five-question set. No expansion unless the smoke meets the documented gates.

Smoke attempt 1: control `5c048eab90dd7cb8` (23.94s), candidate `624967f407f3e767` (8.14s), correctness/citation support both 1.0. **Inconclusive for this option**: the candidate made three loop tool calls, so the existing skip already applied. Its latency gain cannot be attributed to the new skip. Keep the same single question, add a trace marker for the newly skipped case and restrict the new path to fewer than two loop tool calls, then repeat before any expansion.

Smoke repeat: control `fa69df8f5f6841f0` 8.06s, candidate `409149db26af5d26` 8.05s; correctness/support both 1.0. Neither triggered synthesis or the new skip. Still inconclusive; do not expand. Replace the smoke with the other audited retained-abstention case, “What is the standard chemical formula for table salt?” (`08f5075a-61f3-531b-a483-0a11e4c86307`), keeping a single-question comparison. This is the final live smoke attempt for this candidate before recording an inconclusive outcome if the new path remains unexercised.

Salt smoke: unchanged 10.17s → candidate 5.83s, correctness/support both 1.0. The trace confirms the new skip ran with one submitted tool call; the control incurred synthesis. **Smoke passes**, after two inconclusive eclipse comparisons. The 52 relevant code/settings/pipeline checks pass.

Five-question set selected before expansion: table-salt formula (smoke), total solar eclipse (second genuine abstention), term-definition question (qualified abstention with cited topical evidence), Cecilia/Harriet change (false-abstention risk), twin-sister name (normal substantive answer). Item IDs are in the execution payloads and the result artifact. The last three preserve cases where repair must remain available; topic-term matches continue to block the new skip.

Five-question result: control `3f326b0a23660506` (`b740b3f2-bf2f-49b4-b8d2-63cdf288a18e`) → candidate `d289511e9801d4bc` (`dca7d3f7-a46f-49e6-a750-0642abf8a17a`). Mean latency **14.34s → 14.13s (1.5% faster)**. Both per-question and mean correctness gates pass against fresh and historical controls. Eclipse uses the new skip; salt uses the existing skip after additional searches. Synthesis remains active on the three evidence-bearing cases, and synthesis calls fall 5 → 3 overall. The observed five-question speed gain is small and variable; do not project the much larger smoke gain to all questions.

Manual review: the two genuine abstentions remain abstentions; the term-definition answer retains its quoted source context; the twin answer remains correct. Cecilia remains a failed retrieval/answer case: the candidate still abstains from identifying the event, despite receiving a score of 1.0 versus the control's 0.0. That apparent improvement is not manually confirmed and must not be presented as a resolved answer failure. The new skip does not run on this case; both variants still synthesize. No new material grounding regression was found in this comparison. The term-definition and twin citation-support scores rise; neither genuine abstention loses support.

**Decision: adopted — five-question test passed**, with modest observed aggregate speed and explicit mechanism evidence from the smoke and eclipse case. Commit the option, configuration, 52 passing checks and notes separately. Keep it off in later independent experiments; enable it in the final combination. Detailed scored outputs, answers and traces are in `results/lead1-item2-smoke.json`, `results/lead1-item2-smoke-repeat.json`, `results/lead1-item2-salt.json`, and `results/lead1-item2-five.json`.


## Item 3 — citation-only repair

Hypothesis, before implementation: eight baseline submissions had an answer and passage IDs but no inline citations. A smaller model request that assigns citations while copying the original wording exactly can avoid full synthesis expansion. Require sentence-by-sentence evidence IDs, reject any wording changes or unknown IDs, and retain the original synthesis fallback when the model cannot support every claim. This is a model-assisted formatting repair, not a claim that IDs alone prove support.

Smoke: the media-nickname question, QA.csv `a1915174-dbfd-530b-87d5-cc9795361340`. The baseline first answer directly identifies the nickname and dislike; synthesis adds substantial detail and costs 7.5493s. Use only `citation_only_repair=true`; other experimental options, including the newly adopted abstention option, remain off. One control/candidate question first.

Smoke **FAIL / not adopted**: control `8f35ad528292100d` (`bc288738-686a-403c-a440-efbaf2e8fc5b`) 16.79s → candidate `848dfc7df9ce6b62` (`60604c84-c12a-4ab4-a5d2-c1c3bc4e65f7`) 19.93s. Correctness remains 1.0; citation support drops 1.0 → 0.5. Candidate calls rise 3 → 4: one rejected citation-repair request followed by one normal synthesis. The repair trace records applied=false. No five-question expansion. All 55 code checks passed, but that does not override the failed latency experiment. Archive the implementation as `results/lead1-item3-rejected.patch` and remove its production hook, setting and tests before the next candidate. The configuration is retained for reproducing the archived implementation, not as a currently supported setting.


## Item 4 — preserve the supported draft during synthesis

Hypothesis, before implementation: synthesis currently sees the question and evidence but not the existing answer. Supplying the draft with instructions to preserve its supported central claims and repair only unsupported or missing parts may prevent semantic drift and unnecessary regeneration. It must still correct an unsupported draft rather than blindly retain it. This is independent of first-pass citations and the abstention skip.

Smoke: “Who murdered journalist Dag Svensson and his partner Mia Johansson?”, QA.csv `87adacdf-5695-5e07-9cf3-253888a777f8`. Historical synthesis shifted the opening from the physical murderer to the person ordering the murders. Option: `preserve_synthesis_draft=true`. Test one question first; expand only if the actual draft-aware synthesis runs, improves latency and preserves quality.

Initial murder-question comparison is **inconclusive**, despite 25.14s → 18.00s and correctness 1.0 → 0.95: neither variant synthesized, so the new draft-aware path did not run. Do not claim the speed difference as an effect of the option. The candidate answer also has unnecessary background and a confused parenthetical relationship; this is not evidence of improved grounding. Replace the single smoke question with the guardian's medical condition (`e6604c3c-f0f8-59a9-aaa5-08af5cfc4c32`), whose historical synthesis unnecessarily presents related medical terms as separate events. The same isolated candidate remains under test.

Medical smoke: control `a3f1f260beb0bb45` (`4c13bc44-2a58-4d51-8704-310d6936cadb`) 17.47s → candidate `eb7c3adaee680e92` (`676bd997-73e3-41ca-b5fd-ef5fbbe1fb70`) 12.44s. Both run synthesis; correctness is 1.0, citation support falls 1.0 → 0.5. The candidate draft simply states stroke and replacement of the guardian. Its rewrite adds an unsupported claim that he remained in a rehabilitation home for over two years; the cited passage says his first outing was in over two years, which does not establish that residence duration. It also presents the haemorrhage as a later separate event rather than avoiding the chronology ambiguity. Therefore the prompt did not achieve the intended supported-draft preservation.

**FAIL / not adopted**, despite faster latency. No five-question expansion. All 54 code checks passed. Archive source in `results/lead1-item4-rejected.patch`; restore the source and tests to the last accepted state before item 5. Artifacts: `results/lead1-item4-smoke.json` (inconclusive first question), `results/lead1-item4-medical.json` (quality failure).


## Item 5a — unnecessary synthesis output

Hypothesis, before implementation: audited synthesis spends 55.8838s generating output versus 19.2662s processing prompts. Existing rewrites often add headings and unrequested background. Add corpus-agnostic instructions to answer only the actual question while preserving all required facts, qualifications, and supporting citations. No token cap or evidence truncation; this isolates output instructions from evidence selection and draft preservation.

Smoke: the twin-sister question, QA.csv `e02a591d-9ecc-53ff-9885-807890ade4bb`. Its saved rewrite expanded a one-sentence answer into several paragraphs. Option: `concise_synthesis=true`, all other experimental options off. No five-question test until a successful single-question comparison exercises synthesis.

Twin-sister smoke is **inconclusive**: neither run synthesized, and both produced identical long cited answers (15.19s → 13.63s). The option did not run. Replace this single question with the medical-condition question (`e6604c3c-f0f8-59a9-aaa5-08af5cfc4c32`), which exercised synthesis in both previous controls. No expansion yet.

Medical smoke: `8165343fdbe7aef9` (`e1f80bc3-4b37-4e28-9ef5-8f8c7916b759`) → `0d2a1f6e7756ccc9` (`45b1fa1b-1b69-4bc2-a85a-103dbbdaa80e`), total latency 12.34s → 12.14s, correctness 1.0, citation support 1.0 → 0.5. Both run synthesis. Synthesis tokens fall 219 → 101 and generation 4.4288s → 2.2869s, but prompt processing rises 0.0519s → 1.8559s; the net answer-latency difference is only 0.20s. The control appears to reuse more prompt work, so the observed gain is inconclusive rather than a dependable 1.6% saving.

Manual review: both answers contain the unsupported rehabilitation-residence duration. The changed citation score does not establish a new claim-level regression because this same claim is present in control; the evaluator's two explanations disagree about its support. Still, the candidate retains unrelated details and unresolved grounding problems, and no convincing total-latency improvement is established. **Not adopted / inconclusive benefit with unresolved grounding concern.** No five-question expansion. All 54 code checks passed. Source archived in `results/lead1-item5a-rejected.patch` and removed before the separate evidence-selection candidate.


## Item 5b — focus citation-triggered synthesis evidence

Hypothesis, before implementation: for a substantive answer with supplied valid passage IDs but missing inline citations, synthesis currently reranks up to ten collected passages, including unrelated material. Reuse the passages explicitly selected by the submitting agent for this formatting-triggered case. Do not supply the draft text or change synthesis output instructions. Leave abstention, missing-ID, already-cited and sequence-coverage cases on the full existing evidence path. Valid IDs alone do not prove that the draft is supported: the synthesizer must still answer from the selected source passages, and quality/completeness gates determine whether evidence narrowing is acceptable.

Smoke: medical-condition question (`e6604c3c-f0f8-59a9-aaa5-08af5cfc4c32`), where the direct stroke passage already states the requested condition but wider synthesis introduces unnecessary chronology and rehabilitation claims. Option: `focus_synthesis_evidence=true` alone. Test one question first; if it passes, include broad and repair-sensitive questions in the five-question set.

Smoke **PASS**: `231329528d60f74e` (`965b3703-4905-4f24-a298-61fcda300a9f`) → `587d61d2fed9f37e` (`b4156f1e-2cd5-4145-a422-d534efe60da3`), latency **12.37s → 9.39s**, correctness and citation support both 1.0. Both run synthesis; the candidate trace confirms one submitted passage instead of the full ten-row reranked payload. It directly answers stroke with the relevant passage and avoids the control's unrelated rehabilitation duration.

Five-question set selected before expansion: medical-condition smoke, media nickname (several factual details), Amazon question (both reason and location), Cecilia/Harriet (abstention-sensitive repair), and Martin Vanger outcome (sequence and false-premise handling). IDs are pinned in the execution payloads. The latter two must retain full-evidence repair behavior; the multi-part case checks that narrowing does not omit required facts.

Five-question **FAIL / not adopted**: control `7384617b240d1eea` (`09791a7a-87e6-4371-9464-20042bf4beba`) → candidate `4fea0cb21882e45d` (`2cd15b4e-326a-4663-ae82-d6221b159770`), mean **15.632s → 18.526s (18.5% slower)**. Numerical correctness gates pass, but manual review does not. The nickname rewrite improves 15.05s → 9.32s, and medical 10.97s → 7.77s, both with correctness/support 1.0. However, Cecilia worsens from a direct answer identifying the father's drowning to a false abstention, even though the judge assigns both 1.0. Martin's answer adds an insufficiently supported causal claim about pursuit causing death, while retaining support 0.5. The option is deliberately ineligible on these abstention/sequence cases; upstream model/retrieval variation, rather than the evidence-focus branch, accounts for their extra work. Nevertheless, this matched full-question experiment does not demonstrate an overall improvement, and the numerical average hides real answer problems. Do not adopt based only on the two targeted wins.

Archive source in `results/lead1-item5b-rejected.patch` and restore the accepted source. No full-dataset test of this individual candidate. The 55 passing code checks and successful one-question smoke are retained alongside the failed expansion.

## Queue complete; final combination

Accepted options: the user's explicitly adopted `first_pass_citations=true` (known five full-test regressions preserved), plus `skip_prefilled_abstention_synthesis=true` from item 2. Item 1 supplied the audit; items 3, 4, 5a and 5b are not adopted. The final combination contains no rejected implementation. Run a combined smoke comparison on the user's original fortune question against the accepted citation option alone, then the full four pinned datasets sequentially. Record all failures and compare with the original baseline and the previously accepted citation-only full runs. Do not silently make a failing bundle the default.

Combined operational smoke: accepted citation option alone `b2c9d476e260d42a` (`2f0b9260-0403-4c9a-8f60-6bad46efc8ac`) → combination `737033e7c4d6ba3b` (`e7754203-2c34-4164-b5ac-7b414708d8e5`), fortune question 23.92s → 21.16s, correctness 0.975 and citation support 0.5 in both. Neither synthesizes or exercises the new abstention skip, so this is a successful operational/quality smoke, not causal proof of additional latency savings from the skip. Proceed to the planned four full datasets using `configs/lead1-final-combined.json`; all 52 accepted-source code checks pass.


### Final combination: first two complete datasets

Additional Questions: combined run `5115ea549b7afda6`, execution `2e24463b-efc8-427f-8ff6-a338c4c22337`; mean latency 24.2109s versus original 26.7700s and accepted citation-only 26.3827s. Correctness 0.9045 versus 0.7879 / 0.9220. The photo-investigation summary regresses from accepted 0.975 to 0.45 (original 0.5): it follows the wrong photograph/event and incorrectly says no one helped, omitting the requested tracing/helper details. This violates the individual limit against the accepted citation-only run, even though it passes against the weaker original score.

set3: combined `f8568d42613fedde`, execution `03f99cf0-307d-44d8-ad30-247df3668573`; mean 22.1580s versus original 23.7127s and accepted 24.8220s. Correctness 0.9243 versus 0.9867 / 0.8729; the original-baseline mean limit fails. “Who is Lisbeth Salander?” scores 0.54 versus original 1.0 / accepted 0.96 and misses her Milton Security role. The nickname list scores 0.5 versus 1.0 / 1.0 and misses central examples such as Wasp, Mimmi and Plague while listing less relevant aliases. Both fail the individual limit.

The new abstention skip runs zero times in these two datasets, including all three failed questions. Their changed behavior therefore does not isolate an effect of the skip; it illustrates variability in the first-pass citation pipeline and retrieval/model paths. Retain all measured scores and manually observed answer failures without claiming causality from that option. All 26 items have matching dataset snapshots/evaluator identities and zero execution/scoring/telemetry failures. Remaining full runs continue as planned.


### Final combination: right-set-3 complete

Combined run `9cc456c7a664e5d0`, execution `4700d34f-2e58-4f37-997c-275e94f18792`: mean latency 23.4329s versus original 24.0804s and accepted citation-only 23.2218s. Correctness 0.9640 versus 0.9199 / 0.9692; mean limits pass but individual limits fail. Story summary scores 0.7667 versus 1.0 / 1.0 and invents details such as a murdered former lover “Cecilia Steiner” and “Dag Vanger (Henrik's son)”; it also misstates other events. Its judge explanation has inaccuracies (it says some explicitly mentioned facts were omitted), but the answer itself has independently visible factual errors. Berger/Mikael relationship scores 0.4667 versus 0.4833 / 1.0: it covers the affair but omits the requested professional connection/roles and other reference details. The new skip runs zero times in this dataset too. Snapshot/evaluator identities match, and all 28 items have zero execution, scoring or telemetry failures. QA.csv continues.


### Tracking incident during final QA.csv run

At 18:30:12 UTC the shared execution row `b04eff6d-cc71-4600-8c50-6096c0b656b6` was marked failed with “worker stopped while execution was active,” with no result artifact. The actual one-off experiment process remained alive (`millenium-app-run-53ca854a692e`, PID observed 2550871), and Langfuse subsequently showed 21 completed answer tasks, including one beginning at 18:32:29 UTC. The live app had restarted during this interval; its `start_worker()` calls a global `mark_interrupted()` that marks all running rows failed without checking ownership by a different one-off container. Therefore the tracking flag was not treated as a terminal experiment failure, and no duplicate run was started. The normal experiment completion code writes results and updates the row status at the end.

An unrelated concurrent user edit appeared in `app/api/retrieval.py` during the run. It is outside the answering/agent/experiment modules being changed here; those modules do not import `app.api.retrieval`. Leave that edit and AGENTS.md untouched and uncommitted by this task. Document the service restart as an additional timing-condition limitation; do not patch queue ownership during this controlled experiment. Verify the final result and status after the original process exits.


### Final combination complete

QA.csv run `2a57c8c1ee1ba1a5`, execution `b04eff6d-cc71-4600-8c50-6096c0b656b6`, completed all 36 questions and automatically restored the tracker row to completed/error=None after the unrelated worker-start flag incident. Mean latency 16.5517s, correctness 0.9762, support 0.7361. The two new skips are the expected eclipse and table-salt abstentions, both correctness 1.0. A new conviction-answer regression names the financier incorrectly (0.775 correctness).

All four full runs complete: 90 scored questions, no terminal item/scoring/telemetry failures, matching snapshots and evaluator identities. Weighted latency **21.9419s → 20.5630s (6.3% faster)** against original; accepted citation-only was 21.1030s. Correctness **0.9296 → 0.9550**; support **0.7056 → 0.7778**. Four individual failures versus original and six versus the accepted citation-only run remain; set3 fails the original mean gate. The previous five citation-only failures score within the original numerical limit now, but the new skip does not run on those cases, so no causal fix is claimed. Final summary and all-item before/after data: `2026-12-14-lead1-controlled-experiment-summary.md`, `results/2026-12-14-lead1-final-combined.json`. Accepted source passes all 52 checks again after the full runs. No default release/deployment.
