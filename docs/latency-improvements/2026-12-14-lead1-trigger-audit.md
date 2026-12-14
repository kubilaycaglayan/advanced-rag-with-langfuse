# Lead 1: synthesis trigger audit

Fixed execution: `2843bf60-1b22-4f7c-8604-b3e996825329` (`950344a03eab176d`). Read-only SQLite results were joined with Langfuse observations using `fields=basic,io`; this recovered the original plain-text answer and otherwise discarded synthesis responses. No new model calls were made for this audit.

| Question | Missing inline citations | Missing IDs | Abstention detected | Synthesis result | Prompt / generation time |
| --- | --- | --- | --- | --- | --- |
| What Salander used when she was digging herself up? | True | False | False | Accepted | 1.61s / 5.25s |
| According to Cecilia, what event changed Harriet greatly? | False | False | True | Accepted | 1.84s / 4.43s |
| What is armageddon? | False | False | True | Accepted | 1.65s / 2.02s |
| What media nickname is given to Mikael Blomkvist that he intensely dislikes? | True | False | False | Accepted | 1.70s / 5.76s |
| What medical condition leaves Lisbeth Salander's former guardian, Holger Palmgren, hospitalized? | True | False | False | Accepted | 1.77s / 5.44s |
| What is the name of Lisbeth Salander's estranged twin sister? | True | False | False | Accepted | 1.49s / 6.21s |
| Who murdered journalist Dag Svensson and his partner Mia Johansson? | True | False | False | Accepted | 1.47s / 8.80s |
| What academic mathematics book does Lisbeth Salander carry around and memorize? | True | False | False | Accepted | 1.58s / 4.55s |
| Why did Amazon women allegedly cut off one of their breasts, and where did they live? | True | False | False | Accepted | 1.28s / 6.79s |
| What causes a total solar eclipse? | True | True | True | Discarded: no recognized evidence citations | 1.66s / 1.61s |
| What is the standard chemical formula for table salt? | True | True | True | Discarded: no recognized evidence citations | 1.20s / 0.41s |
| What was the nickname of Mikael? | True | False | False | Accepted | 2.02s / 4.61s |

All 12 original answers were recovered from the synthesis observation input. Eight substantive submissions had passage IDs but no inline citations: citation formatting was the sole finalization trigger. The original Cecilia answer already contained three recognized IDs and inline citations; abstention detection triggered its rewrite. The term-definition answer had one valid cited passage and a qualified abstention. Two explicit abstentions had no IDs or inline citations; both had only one counted loop tool call (submit_answer), although scene-probe and prefill retrieval had already run. Neither qualifies for the old two-tool-call synthesis skip. Their synthesis responses have no recognized evidence citations, so the original answers survive despite the model cost.

No question in this synthesis inventory matches the sequence-coverage pattern, and no coverage-rewrite observation occurred. Each question has exactly one synthesis request. Therefore there is no demonstrated duplicate coverage-repair call or independent factual repair-selection defect in this inventory. The actionable routing cases are covered by queue items 2 (abstentions) and 3 (citation-only repair). Queue item 1 is recorded as **audit complete; no independent implementation justified**. Changing the routing solely to rename these cases would not remove model work; implementing citation repair here would duplicate item 3.

Total synthesis prompt processing: 19.2662s. Generation: 55.8838s. Total recorded server duration: 75.8843s. Generation dominates, justifying an output-cost candidate for item 5. These are historical observed costs, not guaranteed savings.

The accepted rewrites are not uniformly helpful: the murder answer changes emphasis from the physical killer to the person ordering the murders; the twin-sister and nickname answers expand substantially; the medical-condition rewrite describes related medical terms as separate events. Initial and rewritten answers have not been independently judge-scored in this audit. Do not assume valid IDs establish sentence-level support.

The artifact `results/2026-12-14-lead1-trigger-audit.json` contains exact original answers, synthesis responses, timing, passage IDs and trace IDs. A submitted ID absent from the ten-row synthesis payload is not automatically invalid: synthesis reranking can discard previously collected evidence.
