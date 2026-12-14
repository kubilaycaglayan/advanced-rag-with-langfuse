# Direct model baseline: prepared experiment

The four Millennium Langfuse datasets are `QA.csv`, `Additional Questions`, `set3`, and `right-set-3`. The experiment uses the model and inference settings from the catalog's current default pipeline (currently v2.27). It does not resolve an index, retrieve passages, call tools, or read book text. Each question is a separate model call with a general prompt that names the three books and their author.

The runner pins each dataset version and uses the existing `answer_correctness_v2` evaluator with the same reference answers and fact rubric as the RAG experiments. Citation support is omitted because this baseline has no retrieved evidence. Langfuse receives the dataset run, one item trace per question, an exact prompt and full answer generation observation, generation latency and token usage, a judge observation, and the correctness score. Local artifacts contain the source revision, model settings, pinned dataset hashes and versions, per-question answers, latency, usage, scores, trace IDs, and Langfuse run URLs. The runner verifies that item traces uploaded before completing.

Run only after review, from the repository root:

```bash
docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app python -m app.experiments.direct_baseline
```

The run writes to `data/millennium/direct-baseline/<execution-id>/`. No baseline run has been started during preparation.
