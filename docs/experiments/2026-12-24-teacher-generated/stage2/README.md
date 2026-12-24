# Stage 2 — Entity-Card Pilot (CPU preparation)

This directory holds Stage 2 configs and helper scripts only. Stage 1 files in the parent directory stay untouched.

## Isolation

- No GPU, Ollama, llama-server, Qdrant writes, or Langfuse calls during preparation.
- Live extraction requires `--confirm-inference` and is deferred until Stage 1 finishes.
- Pass 3 reads passages; it never writes collections or legacy snapshots.
- Prompts, code, and tests stay corpus-agnostic.

## Alignment with the Stage 1 KV freeze

`config.json` matches `freeze_qwen4_kv.py`:

- `llama_server_url`: `http://127.0.0.1:11437`
- `model`: `qwen4:35b-a3b`
- `slot_filename`: `qwen4-35b-a3b-corpus-slot0.bin`
- `id_slot`: `0`
- `think`: `default` (omit `think` / `chat_template_kwargs`)

qwen4exp's chat template injects `Reasoning effort is set to {effort}.` **before** the corpus system message. The freeze prefill omitted `enable_thinking`, so the cached prefix used effort `high`. Sending `enable_thinking=false` or `think=off` rewrites that first system line to `off` and misses the frozen KV cache on the first Stage 2 call. The extractor therefore keeps freeze defaults and can restore slot 0 with `--restore-slot`.

## Offline checks

```bash
python -m unittest tests.test_teacher_entity_cards
python docs/experiments/2026-12-24-teacher-generated/stage2/dry_run_grounder.py
```

## Later live pilot (not started)

Pass 1/2 reuse `app.experiments.full_corpus_baseline.load_corpus_prompt` so `messages[0]` matches the frozen corpus prefix. Optional `--restore-slot` posts `/slots/0?action=restore` with the freeze filename. Calls go to llama-server `/v1/chat/completions` with `cache_prompt=true` and `id_slot=0`.

Success gate: verbatim-quote match rate `>= 0.90` and a valid immutable `entity-claims-v2` artifact.
