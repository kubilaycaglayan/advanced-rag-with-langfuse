# Lead 1: remaining experiments and test cycle

Date: 2026-12-14

## Current status

**Active: the user has authorized starting the controlled experiment queue.**

This plan covers the remaining Lead 1 work: avoiding unnecessary second answer-writing steps while preserving complete answers and supporting citations. Lead 2 remains outside this queue.

The user confirmed that, once work starts, passing candidates should be marked adopted and the next item started automatically. Record failures too. Do not ask for approval at each stage. The user also confirmed that the previously tested `first_pass_citations=true` change belongs in the final combined version, with its known regressions documented. Its adoption is an explicit user decision, not a claim that it passed the full-test quality limits. Integration into the default pipeline remains deferred until the combined stage.

## Baseline and isolation

Use the fixed `v2.27` baseline, Langfuse run `950344a03eab176d`, execution `2843bf60-1b22-4f7c-8604-b3e996825329`, for QA.csv historical comparisons. Its dataset version is `2026-12-09T20:35:17.048000+00:00`. Preserve that version and existing answer/qrels records when selecting questions.

Test each new candidate independently against unmodified `v2.27`, with other experimental options off, including `first_pass_citations`. This identifies each candidate's contribution. Keep successful options separate until the final combined test. If a candidate requires another option to function, document the dependency and compare the dependency alone against dependency plus candidate.

Use a fresh unchanged control for each selected test set, with the same questions, dataset version, evaluators and model settings. Compare with the fixed historical baseline as well. Run controls, candidates and questions sequentially; refresh answer caches and record server/cache conditions. Historical timing is a reference, not guaranteed savings.

## Cycle for every candidate

1. Inspect existing traces and code to establish what work is unnecessary and what evidence it currently contributes. Write a short hypothesis and expected observable effect before editing code.
2. Implement one narrowly scoped, reversible option. Preserve existing repairs outside the targeted case. Keep pipeline prompts corpus-agnostic and retain the released baseline.
3. Select **one question** whose existing trace actually exercises that case. Record its dataset, item ID, expected answer, supporting evidence and baseline behavior. Prefer the user's fortune question when it exercises the change; otherwise choose a more relevant question. Do not put answers, names or question-specific hints into pipeline prompts.
4. Run the relevant code checks and the one-question control/candidate comparison. Inspect the answer, citations and model/tool trace as well as scores. If improvement is unclear because of timing variation, repeat this same question before expanding.
5. If the one-question test fails, record the failure and move to the next queue item. Do not expand that candidate. A materially revised implementation is a new attempt and starts again with one question.
6. If it passes, select and record a **five-question set** before running it. Include the smoke question, related cases, and cases that exercise the repair behavior we must preserve. Use existing Langfuse answers/qrels. Run control and candidate on exactly the same five questions.
7. If the five-question test passes, record **adopted — five-question test passed**, and move automatically to the next item. This means selected for the final combination, not independently proven safe on every dataset or already deployed. If it fails, record **not adopted**, the reason and the evidence, then continue.
8. After every queued candidate has a recorded outcome, combine the adopted successful options and the user's explicitly accepted citation option. Resolve conflicting options before measuring the bundle. Run a combined smoke check and then the full four datasets. Compare with their fixed saved baselines and the accepted citation option alone where attribution is needed. Inspect failures before deciding whether to make the bundle the default.

No full-dataset run for each individual candidate. Full runs are reserved for the final combination unless the user explicitly changes this rule.

## What counts as success

- Total answer latency improves; the intended source of savings is visible in the trace. Removing a cheap tool operation alone does not establish reduced model work.
- Correctness drops by **no more than 0.1 on any question**, relative to both the selected fresh control and the fixed historical baseline where available.
- On the five-question set, mean correctness drops by **no more than 0.05**, using the same comparisons.
- Check completeness, supporting citations, false abstentions and unsupported claims directly. A correctness score alone does not establish grounding. A citation-support score decrease requires reviewing the affected answer; an unresolved material grounding regression fails the test. Do not invent a new numeric citation-score allowance.
- Averages must not hide an individual failure. A faster but incomplete answer does not pass merely because of latency savings.
- Record inconclusive measurements as inconclusive, not adopted. Retest only the small affected case when needed to reach a justified decision.

## Preparation needed before implementations

Complete a read-only audit of the 12 synthesis calls in the fixed QA.csv baseline. For each, record the actual trigger(s): missing inline citations, missing passage IDs, abstention detection or sequence coverage. Check whether the submitted IDs were valid, what evidence was visible, whether synthesis was accepted or discarded, and how facts/citations changed. Separate prompt-processing time from generation time using recorded telemetry; report missing measurements explicitly.

These are measurements and prerequisites, not changes to implement or speed improvements to claim. In particular, adding trigger logging is not itself a successful latency optimization. If a historical trigger cannot be reconstructed, document that limit before proposing additional instrumentation.

## Remaining implementation queue

Each row is a candidate direction, not permission to make the listed change without checking its evidence first. Select the smallest defensible implementation after the audit. If the audit finds no avoidable work for a row, record **no justified change** and move on instead of inventing an optimization.

| Order | Candidate direction | Evidence to establish first | Initial question selection | Five-question coverage |
| --- | --- | --- | --- | --- |
| 1 | Choose the repair based on the actual defect, instead of always writing a new answer | Which triggers overlap; whether formatting, factual and coverage defects can be distinguished reliably | A historical redundant repair with a clearly established trigger | Smoke case plus distinct repair triggers; retain a case needing factual or sequence repair |
| 2 | Avoid rewriting a justified “not enough evidence” answer | Why retained abstentions still incurred a model call; whether retrieved evidence genuinely answers the question | A recorded abstention that was retained after synthesis | Genuine missing evidence, misleading topical matches, and an apparent abstention where synthesis finds a supported answer |
| 3 | Repair citation-only defects without regenerating the whole answer | Whether the original factual claims are supported and citation locations can be assigned without guessing | A substantive uncited submission with directly supporting passage IDs, such as the media-nickname question | Single-claim and multi-claim answers, several supporting passages, invalid/missing IDs, and an unsupported claim that must not receive a citation |
| 4 | Preserve a correct first answer when a factual or coverage repair is needed | Which rewrites correct errors versus introduce changes or ambiguity; what minimal repair preserves full support | A historical rewrite that changes a central fact, such as the journalist/partner murders question | Required correction, already-correct answer, multi-part answer, sequence coverage and conflicting evidence |
| 5 | Reduce the cost of necessary rewrites | Prompt-processing versus generation costs; whether long evidence or unrequested output causes the expense | A necessary synthesis call with measured excess context or output | Short and broad answers, evidence spread over passages, essential qualifications and coverage-sensitive answers |

For item 5, evidence selection and output-length changes are separate attempts if both are warranted. Change one at a time and apply the same one-question → five-question cycle to each. Do not combine two untested changes in one candidate.

Question examples identify existing test data only. They are not pipeline prompt content. Confirm the final smoke and five-question item IDs before each run; do not preselect an unsuitable question merely to keep the same list.

## Result tracker

| Candidate | Status | Evidence/report | Included in final combination? |
| --- | --- | --- | --- |
| First-pass citation instruction | Adopted by explicit user decision despite full-test regressions | `2026-12-14-lead1-first-pass-citations-experiment.md`; `2026-12-14-lead1-four-datasets-experiment.md` | Yes, as the user confirmed; retain five known individual correctness regressions as regression checks |
| 1. Repair selection | Audit complete; no independent change justified | `2026-12-14-lead1-trigger-audit.md`; actionable cases proceed as items 2 and 3 | No separate option |
| 2. Justified abstentions | Adopted — five-question test passed; 1.5% mean improvement | `2026-12-14-lead1-controlled-experiment-log.md` | Yes: `skip_prefilled_abstention_synthesis=true` |
| 3. Citation-only repair | Not adopted — smoke slower and repair rejected; no expansion | `results/lead1-item3-smoke.json`; archived implementation patch | No |
| 4. Preserve factual content during repair | Not adopted — medical smoke added unsupported details; no expansion | `results/lead1-item4-medical.json`; archived implementation patch | No |
| 5. Necessary rewrite cost | Neither adopted: 5a inconclusive; 5b failed five-question expansion | `2026-12-14-lead1-controlled-experiment-log.md` | No |

For every attempt, record: the hypothesis, code/config identity, baseline identity, selected item IDs and dataset versions, run/execution IDs, latency, correctness, citation support, answer/citation review, model calls, synthesis calls, prompt and generation costs, relevant tool use, pass/fail/inconclusive decision and reason. Keep both successful and failed attempts in the experiment log. Preserve the existing recorded scores even when a judge explanation appears questionable; document manual review separately.

## Final combined regression checks

Retain the five known regressions from the accepted citation change: the top-ten character list, motivation for working for Henrik, survival after the head wound, the attempted shooting of Mikael, and the hospital killing. The final report must show whether the bundle repairs, preserves or worsens each issue. The user's acceptance of the citation option is not permission to hide further regressions in new candidates.

Full datasets: QA.csv (36), Additional Questions (11), set3 (15), right-set-3 (28), using the pinned versions recorded in the four-dataset report. Total: 90 questions. Report each dataset separately as well as weighted totals. Do not silently adopt a failing combined bundle; record the outcome and bring unresolved conflicts back to the user.

## Ready state

The user authorized starting after preparation. Continue automatically after each passing five-question test, commit each adopted change with its code and docs, and include the previously accepted citation change in the final combination. The tracker above records live progress.


Execution started after the user activated the goal. Commit each adopted change with its code, configuration, tests and research notes. Leave unrelated user edits out of those commits.


## Completion

The controlled queue and final combination were completed. Item 1's audit found no independent implementation; item 2 was adopted and committed as `4a1a133`; items 3, 4, 5a and 5b were not adopted and their implementations were archived/removed. The user's previously adopted citation change is committed as `cf30d58`. The accepted options were combined and tested on all 90 questions across the four pinned datasets after a combined smoke. Every attempt, including inconclusive and failed tests, is retained.

Final weighted latency is 20.5630s versus original 21.9419s (6.3% faster), correctness 0.9550 versus 0.9296, but individual and set3 mean correctness limits fail. No default release/deployment was made. Full evidence, remaining regressions, manual review and the run-tracking incident are in `2026-12-14-lead1-controlled-experiment-summary.md`. Both adopted changes include their code and documentation in separate commits.
