# Archive quality metrics, 2026-12-27

Filled the blank quality cells on the top local Millennium archive rows by scoring recorded Langfuse traces. Answering pipelines were not rerun. Ranking, correctness, latency, cost, and existing v2.51 Faith/Rel values were left unchanged.

## Qrels

`corpora/millennium/retrieval-qrels.json` stayed at version 5 on `millennium_books_a7ebc5a988df037cd2ee`. Collection-specific sidecars were remapped by unique quote plus book and paragraph:

- `corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json` for v2.51 (`402` rewritten IDs)
- `corpora/millennium/retrieval-qrels.v5-6ceed065d4141e932cac.json` for v2.33 (`402` IDs already present)

## Scoring

Retrieval used direct-only headline metrics, Hit@K for single-evidence questions, and skipped broad or not-ready qrels. Search extraction reads `tool: semantic_search`, `tool: keyword_search`, and tool-scale cache search lists. Thirty-hit dense or scene probes stay out of P@K and the assembled-context union.

v2.51 was scored retrieval-only so existing Faith/Rel cells were not rejudged. v2.33 Faith/Rel used local `qwen3:8b`. Faith stayed blank when the recorded agent context could not be verified.

| Row | Dataset | Execution | Sidecar collection | Coverage |
| --- | --- | --- | --- | --- |
| v2.51 | QA.csv | `8e6953e4-2ad9-4c57-9858-18327998acdb` | `59b17360` | P@5 2/36, SetP 5/36, CtxR 5/36 |
| v2.51 | set3 | `de3e9bde-458d-407c-9ede-aef5ba316cc0` | `59b17360` | P@5 8/15, SetP 13/15, CtxR 13/15 |
| v2.51 | right-set-3 | `65a15231-f07d-41a6-805d-cc2a0cb099b5` | `59b17360` | P@5 13/28, SetP 24/28, CtxR 23/28 |
| v2.51 | Additional Questions | `e2c37aee-4a1e-4361-a30b-64658ce19068` | `59b17360` | P@5 7/11, SetP 9/11, CtxR 9/11 |
| v2.33 | QA.csv | `08c638b7-cd1e-43f1-9266-4e29768ab1e2` | `6ceed065` | P@5 4/36, SetP 5/36, CtxR 5/36, Faith 23/36, Rel 36/36 |
| v2.33 | right-set-3 | `ea436f77-bf3f-434a-9f5a-ff397f539b35` | `6ceed065` | P@5 17/28, SetP 24/28, CtxR 23/28, Faith 26/28, Rel 28/28 |

P@10 stayed blank on these rows because recorded search lists stayed under 10 hits. QA.csv retrieval coverage is thin because 28 items are still `awaiting_user`. Per-item results are in the JSON files beside this note.
