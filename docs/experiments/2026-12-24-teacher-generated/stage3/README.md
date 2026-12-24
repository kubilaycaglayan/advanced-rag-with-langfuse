# Stage 3 — Full Entity Cards + Eval (CPU preparation)

This harness evaluates `v2.34` with a teacher `ec2_<build_id>` entity index. It does not extract cards and does not write Qdrant collections.

## Isolation

- Preparation is CPU-only: no GPU, Ollama, llama-server, Langfuse, or Qdrant writes.
- Live evaluation requires `--confirm-eval` and is deferred until the Stage 2 artifact exists.
- Prompts and answering instructions stay unchanged; only `agent_model` and `entity_index` are overridden.

## Command (later)

```bash
python docs/experiments/2026-12-24-teacher-generated/stage3/run_stage3_eval.py \
  --entity-index ec2_<build_id> \
  --confirm-eval
```

Defaults:

- pipeline `v2.34`
- answering model `qwen3:4b-instruct-2507-q4_K_M`
- optional `--model qwen3:8b` fallback
- one excluded warm-up item per dataset, then all 4 datasets
- automatic comparison against `../stage1-4b-baseline-summary.json` for correctness, citation support, and latency

## Offline checks

```bash
python -m unittest tests.test_teacher_stage3_stage4
```
