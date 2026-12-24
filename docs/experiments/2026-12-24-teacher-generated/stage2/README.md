# Stage 2 — Entity-Card Pilot (CPU preparation)

This directory holds Stage 2 configs and helper scripts only. Stage 1 files in the parent directory stay untouched.

## Isolation

- No GPU, Ollama, llama-server, Qdrant writes, or Langfuse calls during preparation.
- Live extraction requires `--confirm-inference` and is deferred until Stage 1 finishes.
- Pass 3 reads passages; it never writes collections or legacy snapshots.
- Prompts, code, and tests stay corpus-agnostic.

## Offline checks

```bash
python -m unittest tests.test_teacher_entity_cards
python docs/experiments/2026-12-24-teacher-generated/stage2/dry_run_grounder.py
```

## Later live pilot (not started)

Pass 1/2 reuse `app.experiments.full_corpus_baseline.load_corpus_prompt` so `messages[0]` matches the frozen corpus prefix. Calls go to llama-server `/v1/chat/completions` with `cache_prompt=true` and `id_slot=0`.

Success gate: verbatim-quote match rate `>= 0.90` and a valid immutable `entity-claims-v2` artifact.
