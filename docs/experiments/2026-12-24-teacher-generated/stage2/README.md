# Stage 2 — Entity-Card Pilot (CPU preparation)

This directory holds Stage 2 configs and helper scripts only. Stage 1 files in the parent directory stay untouched.

## Isolation

- No GPU, Ollama, llama-server, Qdrant writes, or Langfuse calls during preparation.
- Live extraction requires `--confirm-inference` and is deferred until Stage 1 finishes.
- Pass 3 reads passages; it never writes collections or legacy snapshots.
- Prompts, code, and tests stay corpus-agnostic.

## Alignment with the Stage 1 KV freeze

`config.json` matches the no-thinking MTP KV freeze created by `freeze_qwen4_kv.py`:

- `llama_server_url`: `http://127.0.0.1:11437`
- `model`: `qwen4:35b-a3b`
- `slot_filename`: `qwen4-35b-a3b-corpus-slot0-nothink.bin`
- `id_slot`: `0`
- `stream`: `true` (override with `--no-stream`)
- `think`: `off` (sends `chat_template_kwargs: {"enable_thinking": false}` and omits top-level `think`)
- Speculative decoding: MTP (`--spec-type draft-mtp`, `--spec-draft-n-max 4`, `--spec-draft-backend-sampling`)

qwen4exp's chat template injects `Reasoning effort is set to {effort}.` **before** the corpus system message. The Stage 1 no-thinking MTP KV freeze prefills with `chat_template_kwargs: {"enable_thinking": false}` so the cached prefix uses reasoning effort `off`. Every Stage 2 extraction call always sends `chat_template_kwargs: {"enable_thinking": false}` (and rejects thinking-enabled requests on a frozen prefix) so Pass 1/Pass 2 hit the frozen KV cache with MTP speculative decoding enabled. Slot 0 can be restored from disk with `--restore-slot`.

## Bounded Pass 1 roster caps

Pass 1 uses `PASS1_CLASS_LIMITS` in `app/entity_cards/teacher_prompts.py` to keep the global roster focused on high-value entities (~80–108 max across all 7 classes) rather than exhausting thousands of minor one-off mentions:

- `person`: 40
- `organization`: 15
- `place`: 15
- `event`: 15
- `object`: 10
- `publication`: 8
- `unknown`: 5

Each class prioritizes the most central/recurring entities, entities with aliases/nicknames/titles/code names/alternate identities (including official vs informal names), and entities with colliding names. Minor one-off background mentions without aliases, collisions, or recurring plot roles are omitted and handled at query time by existing keyword/passage search; Stage 3 Langfuse evaluation will verify zero regression on minor entities before considering any cap adjustments.

## Live streaming & raw reply preservation

Extraction enables SSE streaming (`stream=true`) by default via `config.json` (toggle with `--stream` / `--no-stream`):

- **Live token peeking:** Watch tokens flush in real time with `tail -f docs/experiments/2026-12-24-teacher-generated/stage2/run/live-stream.txt`. Each attempt starts with a `=== <target_key> attempt <N> ===` header line.
- **Raw reply archive:** Every attempt writes its complete raw reply to `docs/experiments/2026-12-24-teacher-generated/stage2/run/raw/<safe_key>-attempt<N>.txt` **before** JSON parsing and schema validation, so raw output is preserved even if a reply has a JSON formatting error.

## Offline checks

```bash
python -m unittest tests.test_teacher_entity_cards
python docs/experiments/2026-12-24-teacher-generated/stage2/dry_run_grounder.py
```

## Later live pilot (not started)

Pass 1/2 reuse `app.experiments.full_corpus_baseline.load_corpus_prompt` so `messages[0]` matches the frozen corpus prefix. Optional `--restore-slot` posts `/slots/0?action=restore` with the freeze filename. Calls go to llama-server `/v1/chat/completions` with `cache_prompt=true` and `id_slot=0`.

Success gate: verbatim-quote match rate `>= 0.90` and a valid immutable `entity-claims-v2` artifact.
