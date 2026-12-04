# QA.csv local-model experiment preparation

Prepared 2026-12-02. Run from the repository root with:

```bash
bash docs/experiments/2026-12-02-qa-v2.20-qwen3.6-35b/run.sh
```

The run uses the released v2.20 pipeline with an explicit Ollama override for `qwen3.6:35b`. This resolves as derived pipeline `derived-v2.20-1cdd51ff`. The pinned Langfuse `QA.csv` snapshot is `2026-11-30T14:14:59.805000+00:00`, dataset ID `cmv7zo6nw0007pa7t55mno068`, with 36 items. Cache bypass keeps the experiment isolated from stored answers and intermediate results. The script uses a one-off app container, mounts Git, and sets Git safe-directory as required by `AGENTS.md`.

## Completed run

The full run completed on 2026-12-02 with execution ID `52594a23-e412-4e1d-9e13-d4ea54f01a75` and experiment ID `b9b11df7ca1c2aa3`. All 36 items completed; there were no item, evaluator, telemetry, or quality-scorer errors. The [Langfuse dataset run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/b9b11df7ca1c2aa3) and `data/millennium/executions/52594a23-e412-4e1d-9e13-d4ea54f01a75/results.json` contain the full answers and built-in scores.

| Metric | Mean | Valid items |
|---|---:|---:|
| Answer correctness v2 | 0.8058 | 36 |
| Citation support v1 | 0.6143 | 35 |
| Retrieval precision at 5 | 0.3325 | 4 |
| Retrieval precision at 10 | 0.2000 | 2 |
| Retrieval hit at 5 | 0.5000 | 1 |
| Retrieval hit at 10 | 1.0000 | 1 |
| Retrieved set precision | 0.1197 | 5 |
| Context recall | 0.5700 | 5 |
| Answer faithfulness | 0.6794 | 23 |
| Answer relevancy | 0.9028 | 36 |

Mean answer latency was 30.34 seconds across 36 items; one answer abstained. Quality metrics were scored from the completed traces using `qwen3.6:35b-judge-16k` and are saved per item in [quality-metrics.json](quality-metrics.json). Retrieval coverage is limited by qrels readiness and available search calls. Faithfulness was unavailable on 13 answers: 10 used an unsupported synthesis or stopping path, two may have been rewritten after the agent response, and one had missing or malformed tool responses.

To resume or repeat quality scoring for this execution, run the batch scorer in a one-off app container with the repository and Git mounts described in `AGENTS.md`. It skips items already present in `quality-metrics.json`.
