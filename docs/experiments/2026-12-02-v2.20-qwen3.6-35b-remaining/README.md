# Remaining Millennium datasets with local qwen3.6:35b

Completed 2026-12-02. All three experiments used v2.20 with the explicit Ollama `qwen3.6:35b` override and cache bypass. The one-off app container included the Git mount and safe-directory settings required by `AGENTS.md`. Dataset snapshots were pinned before running.

| Dataset | Snapshot version | Items | Execution ID | Experiment ID |
|---|---|---:|---|---|
| set3 | 2026-11-30T14:14:59.843000+00:00 | 15 | `e3d75cfb-30f4-44bf-a419-e0d787fb9c77` | `0f30e0fc23f54114` |
| right-set-3 | 2026-11-30T14:23:35.216000+00:00 | 28 | `2b18c9d7-ba8d-40b0-a377-d6028e8a8c60` | `152d013050ea30e0` |
| Additional Questions | 2026-11-30T11:07:56.984000+00:00 | 11 | `2c7daea6-cabb-4fa7-8b72-89eb0a3e1dd8` | `5348b29fe19dd5a9` |

All 54 items completed. There were no item, built-in evaluator, telemetry, or quality-scorer errors. No answer abstained. The item-level answer and built-in score artifacts are under `data/millennium/executions/<execution ID>/results.json`. The item-level quality scores are in [quality-set3.json](quality-set3.json), [quality-right-set-3.json](quality-right-set-3.json), and [quality-additional.json](quality-additional.json).

## Quality metrics

Each cell shows **mean (valid items)**. The built-in correctness and citation judges used `qwen3:8b`; trace-based faithfulness and relevancy used `qwen3.6:35b-judge-16k`.

| Metric | set3 | right-set-3 | Additional Questions |
|---|---:|---:|---:|
| Answer correctness v2 | 0.916 (15) | 0.817 (28) | 0.542 (11) |
| Citation support v1 | 0.700 (15) | 0.714 (28) | 0.818 (11) |
| Retrieval precision at 5 | 0.052 (9) | 0.060 (15) | 0.050 (4) |
| Retrieval precision at 10 | 0.050 (2) | 0.038 (5) | 0.050 (2) |
| Retrieved set precision | 0.051 (13) | 0.034 (24) | 0.029 (9) |
| Context recall | 0.538 (13) | 0.377 (23) | 0.500 (9) |
| Answer faithfulness | 0.849 (12) | 0.784 (21) | 0.830 (7) |
| Answer relevancy | 1.000 (15) | 0.964 (28) | 0.864 (11) |
| Mean answer latency, seconds | 30.23 (15) | 28.97 (28) | 43.00 (11) |

Retrieval metrics apply only when qrels are ready and a suitable search call or assembled context is present. Two Additional Questions have no retrieval qrels, so their faithfulness and relevancy were scored locally from the same trace and judge functions without retrieval scores or Langfuse quality spans. Faithfulness was unavailable on 3 set3, 7 right-set-3, and 4 Additional Questions traces because the final answer used an unsupported synthesis or rewrite path, or its tool responses were missing or malformed. No retrieval Hit@K values were produced for these runs.

Reproduce a run with `bash docs/experiments/2026-12-02-v2.20-qwen3.6-35b-remaining/run.sh set3`, replacing `set3` with `right-set-3` or `additional`. The quality scorer takes the dataset key and execution ID as arguments and saves each item after scoring it.
