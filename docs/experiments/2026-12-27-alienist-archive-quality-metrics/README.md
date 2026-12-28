# Alienist archive quality metrics, 2026-12-27

Filled the blank quality cells on the Alienist set-1 `v2.51-qwen4:35b-a3b` archive row by scoring the recorded Langfuse traces. The answering pipeline was not rerun. Ranking, correctness, latency, and cost were left unchanged.

## Qrels

`corpora/thealienist/retrieval-qrels.json` stayed at version 2 on `thealienist_books_b579fad4de89e8892f26`. The v2.51 execution used `thealienist_books_036190559990bc1ffe47`. Unique quote plus book and paragraph remap wrote `corpora/thealienist/retrieval-qrels.v2-036190559990bc1ffe47.json` with all 70 gold IDs unchanged.

## Scoring

Retrieval used direct-only headline metrics and skipped no set-1 items; all 14 qrels are ready. Search extraction reads tool search spans and tool-scale cache search lists. Thirty-hit dense or scene probes stay out of P@K and the assembled-context union.

Faith/Rel used local `qwen3:8b`. Faith stayed blank when the recorded agent context could not be verified.

| Row | Dataset | Execution | Sidecar collection | Coverage |
| --- | --- | --- | --- | --- |
| v2.51 | set-1 | `107242ef-8fcd-4ca0-8ca3-e916c3fbeafe` | `03619055` | P@5 11/14, SetP 14/14, CtxR 14/14, Faith 13/14, Rel 14/14 |

P@10 stayed blank because recorded search lists stayed under 10 hits. Hit@K stayed blank because set-1 has no single-evidence qrels. Per-item results are in the JSON files beside this note.

Older Alienist set-1 rows already have retrieval, Faith, and Rel values. Their remaining blanks are Hit@K, which this dataset does not support.
