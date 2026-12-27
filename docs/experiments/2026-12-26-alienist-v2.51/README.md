# Alienist v2.51 set-1

Released default pipeline `v2.51` (`qwen4:35b-a3b`) on Langfuse project `thealienist`, dataset `set-1`, version `2026-10-22T08:23:48.493000+00:00`. Cache mode `bypass`. Judges: `answer_correctness_v2` and `citation_support_v1` on `qwen3:8b`.

Teacher indexes were built and published first. The live stack stayed on Millennium. Runs used one-off Alienist app containers.

## Teacher indexes

See [teacher-index-build.md](teacher-index-build.md). Resolve of `v2.51` with `CORPUS_ID=thealienist` returned:

- `entity_index`: `ec2_9b831d6880bcfaa6d3cad879580c5f110c82f201916a1833439c480f2588f7d7`
- `teacher_events_path`: `/data/thealienist/teacher-indexes/timeline-events.json`
- `teacher_hierarchy_path`: `/data/thealienist/teacher-indexes/hierarchy.json`

## Warm-up

Item `2d9a46bc-2e03-5686-a3cf-5eef4f8d2880`. Execution `ac67d23c-6d82-46e1-989d-93db49f2c3f0`. Completed 1/1, both evaluator scores present, Alienist teacher indexes in the run manifest.

| Metric | Value |
|---|---:|
| Answer correctness | 1.0 |
| Citation support | 1.0 |
| Latency | 26.98 s |
| Langfuse run | [ce042250ed77a872](http://127.0.0.1:28420/project/cmvj9vofj001jmj7t7ng23o63/datasets/cmvj9y4060029mj7t4s82us89/runs/ce042250ed77a872) |

Warm-up scores are excluded from the full-set comparison.

## Full set-1

Execution `107242ef-8fcd-4ca0-8ca3-e916c3fbeafe`. 14/14 scored, 0 answer failures, 0 evaluation failures, 0 telemetry failures. All 14 traces are in project `thealienist`.

| Metric | Value |
|---|---:|
| Answer correctness | 0.8571 |
| Citation support | 0.8929 |
| Mean latency | 12.46 s |
| Median latency | 11.99 s |
| Langfuse run | [73137409e30f9501](http://127.0.0.1:28420/project/cmvj9vofj001jmj7t7ng23o63/datasets/cmvj9y4060029mj7t4s82us89/runs/73137409e30f9501) |

| Item | Correctness | Citation | Latency (s) |
|---|---:|---:|---:|
| `88e3874f-0af5-5234-9c17-9a35345c45c7` | 1.0 | 1.0 | 8.38 |
| `30f0775d-66b8-569c-b87b-30a4ed0649cb` | 1.0 | 1.0 | 12.02 |
| `90abd137-d1d0-5b76-8e2c-462b7ea19f74` | 1.0 | 1.0 | 11.16 |
| `a58da51b-d066-5eb7-8c68-4b8badb4a52b` | 1.0 | 1.0 | 12.73 |
| `26734d08-3de8-5158-8c5b-18deb61f7de8` | 1.0 | 1.0 | 15.20 |
| `994407c7-1757-5093-92f1-a92874e9cae1` | 1.0 | 1.0 | 11.96 |
| `13d2133f-78f1-5ed6-87aa-ed6c495265bc` | 1.0 | 1.0 | 17.43 |
| `da2df1d0-e929-527e-932e-f1e610207524` | 0.5 | 0.5 | 16.99 |
| `6752f8a7-d52e-502c-977d-833cea33b4ea` | 1.0 | 1.0 | 6.12 |
| `bf6a97dd-c087-5f11-a5bf-6e49e9192ee3` | 0.5 | 1.0 | 10.88 |
| `4a4cc6c4-84ee-5d16-a1b4-38474ea9f675` | 1.0 | 1.0 | 7.74 |
| `7b95d08d-eb14-5c9a-bd49-5cb14460e39f` | 1.0 | 1.0 | 13.56 |
| `61875a8f-498b-53e6-9dda-cc999d5bb53d` | 0.0 | 0.5 | 20.16 |
| `2d9a46bc-2e03-5686-a3cf-5eef4f8d2880` | 1.0 | 0.5 | 10.06 |

## Comparison with earlier Alienist set-1 runs

| Pipeline | Model | Correctness | Citation support | Mean latency |
|---|---|---:|---:|---:|
| v2.12 | local Qwen 3.6 35B | 0.7143 | 0.7857 | — |
| v2.27 | local `qwen4:35b-a3b` | 0.8929 | 0.8929 | 27.54 s |
| v2.51 | local `qwen4:35b-a3b` | 0.8571 | 0.8929 | 12.46 s |

v2.51 citation support matches the earlier local v2.27 run. Mean correctness is 0.0357 below that v2.27 run. Mean latency is 15.08 s lower.
