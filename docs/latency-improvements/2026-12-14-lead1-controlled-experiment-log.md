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
