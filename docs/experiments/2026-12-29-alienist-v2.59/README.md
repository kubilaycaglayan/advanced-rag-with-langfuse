# Alienist v2.59 set-1

Released default pipeline `v2.59` (`qwen4:35b-a3b`, `teacher_hierarchy_broad_prefill=true`) evaluated on Langfuse project `thealienist`, dataset `set-1`, version `2026-10-22T08:23:48.493000+00:00`. Cache mode `bypass`. Judges: `answer_correctness_v2` and `citation_support_v1` on `qwen3:8b`.

Ran in a one-off Alienist app container while the live stack remained healthy on Millennium (`v2.59`).

## Resolved Alienist Identity

- `pipeline_id`: `pipeline-v2.59-6ee19844` (`status=released`, `derived=false`)
- `entity_index`: `ec2_9b831d6880bcfaa6d3cad879580c5f110c82f201916a1833439c480f2588f7d7`
- `teacher_events_path`: `/data/thealienist/teacher-indexes/timeline-events.json`
- `teacher_hierarchy_path`: `/data/thealienist/teacher-indexes/hierarchy.json`

## Warm-up

Item `2d9a46bc-2e03-5686-a3cf-5eef4f8d2880`. Execution `fb9eb17a-2f19-4196-ad36-f27d18a50953`. Completed 1/1 (`1.0` correctness, `1.0` citation support, `16.91s`). Langfuse run: [b6a3572f4427bd6f](http://127.0.0.1:28420/project/cmvj9vofj001jmj7t7ng23o63/datasets/cmvj9y4060029mj7t4s82us89/runs/b6a3572f4427bd6f).

## Full set-1 (14 items)

Execution `eafc4309-e8b8-4a96-92e3-9cef91f8446b`. 14/14 completed, 0 answer failures, 0 evaluation failures, 0 telemetry failures. Langfuse run: [83fad5762150df9a](http://127.0.0.1:28420/project/cmvj9vofj001jmj7t7ng23o63/datasets/cmvj9y4060029mj7t4s82us89/runs/83fad5762150df9a).

| Pipeline | Model | Correctness (`answer_correctness_v2`) | Citation Support (`citation_support_v1`) | Mean Latency | Median Latency | Mean TTFT |
|---|---|---:|---:|---:|---:|---:|
| `v2.51` | `qwen4:35b-a3b` | 0.8571 | 0.8929 | 12.46s | 11.99s | — |
| **`v2.59`** | **`qwen4:35b-a3b`** | **0.8571** | **0.8571** | **13.33s** | **13.66s** | **8.93s** |

| Item | Trace ID | Correctness | Citation | Latency (s) | Tools | Hierarchy Prefill |
|---|---|---:|---:|---:|---:|---|
| `88e3874f-0af5-5234-9c17-9a35345c45c7` | `bbd14bd4f2c97f46aee803301dc08409` | 1.0 | 1.0 | 6.66 | 0 | `empty` |
| `30f0775d-66b8-569c-b87b-30a4ed0649cb` | `0252044a0cb2d1b133c5537e6f8f2b39` | 0.0 | 0.5 | 16.79 | 4 | `success` |
| `90abd137-d1d0-5b76-8e2c-462b7ea19f74` | `a122f23aec697f3b2536e426a4d30a30` | 1.0 | 1.0 | 9.91 | 3 | `empty` |
| `a58da51b-d066-5eb7-8c68-4b8badb4a52b` | `645b32dc075d768eb12ad266cffc5823` | 1.0 | 1.0 | 12.96 | 4 | `empty` |
| `26734d08-3de8-5158-8c5b-18deb61f7de8` | `79fae7c2be7a56257916b0a10658bfaa` | 1.0 | 1.0 | 13.66 | 3 | `success` |
| `994407c7-1757-5093-92f1-a92874e9cae1` | `8fb52aef3942f8f2b0f01aeeb49c91c9` | 1.0 | 1.0 | 14.62 | 4 | `empty` |
| `13d2133f-78f1-5ed6-87aa-ed6c495265bc` | `aca59e250f8a1bafe6ba509066878f61` | 1.0 | 1.0 | 15.37 | 4 | `success` |
| `da2df1d0-e929-527e-932e-f1e610207524` | `b581ee51f570b77338b1fe9494eeb78c` | 1.0 | 0.5 | 17.63 | 4 | `success` |
| `6752f8a7-d52e-502c-977d-833cea33b4ea` | `130a2c3f84f94cd1cb34b066a93e1de4` | 1.0 | 1.0 | 6.14 | 1 | `empty` |
| `bf6a97dd-c087-5f11-a5bf-6e49e9192ee3` | `96f097dc502c04062f846509b70a7a96` | 0.0 | 1.0 | 13.61 | 4 | `empty` |
| `4a4cc6c4-84ee-5d16-a1b4-38474ea9f675` | `5f43a2dbc0c13c9f15a8e52fd4667a54` | 1.0 | 1.0 | 11.46 | 4 | `empty` |
| `7b95d08d-eb14-5c9a-bd49-5cb14460e39f` | `ae65e3e3279a5b4519930391016bdcd9` | 1.0 | 1.0 | 18.19 | 4 | `empty` |
| `61875a8f-498b-53e6-9dda-cc999d5bb53d` | `4807ff65dc23a5c0915d7e1bdc69e8d3` | 1.0 | 0.5 | 19.17 | 4 | `empty` |
| `2d9a46bc-2e03-5686-a3cf-5eef4f8d2880` | `a0bfd7a62cfd28e8f6e4ac30860e9241` | 1.0 | 0.5 | 10.42 | 4 | `success` |

## Cross-Corpus Ambiguous Overview Check

- Question: `"What is this about?"` (`cache_mode=bypass`, trace `0d65aa4decab28a11081f3bcb88be26b`)
- Result: `9.53s`, `0` tool calls (Turn 1), `teacher_hierarchy_lookup=success` — returned a grounded corpus overview of *The Alienist* by Caleb Carr (1896 New York City, Theodore Roosevelt, Laszlo Kreizler), confirming corpus-agnostic behavior.
