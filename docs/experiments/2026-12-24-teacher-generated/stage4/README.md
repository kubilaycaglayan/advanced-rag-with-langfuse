# Stage 4 — Timeline and Hierarchical Summaries

These extractors reuse the Stage 1 frozen corpus prefix (`load_corpus_prompt`) and llama-server slot 0. They write local JSON/JSONL only.

## Isolation

- Live extraction requires `--confirm-inference`.
- Existing passage and scene collections stay untouched. Summary output is a new hierarchy JSON plus scene records ready for a later versioned collection.
- Prompts, code, and tests stay corpus-agnostic.
- Timeline extraction is bounded per document. Do not request one unbounded whole-corpus timeline.
- Summary extraction is bounded: one corpus-arcs call, one macro call per document, then chapter/scene batches of 4-6 chapters. Do not request an entire document tree in one call.

## Outputs

- Timeline: quote-grounded chronological events formatted for `EventCatalog` as `{fact, people, members}` plus a `quote-spans-v6` gate report (`>= 0.90`).
- Summaries: document/chapter/scene hierarchy JSON and `scenes.jsonl` for a future versioned scene collection.

## Offline checks

```bash
python -m unittest tests.test_teacher_stage3_stage4
```

## Live extraction

```bash
python docs/experiments/2026-12-24-teacher-generated/stage4/run_timeline.py \
  --corpus-dir corpora/<corpus>/books \
  --passages docs/experiments/2026-12-24-teacher-generated/stage2/run/passages-v2.34.json \
  --confirm-inference
python docs/experiments/2026-12-24-teacher-generated/stage4/run_summaries.py \
  --corpus-dir corpora/<corpus>/books \
  --passages docs/experiments/2026-12-24-teacher-generated/stage2/run/passages-v2.34.json \
  --confirm-inference
```
