# Lead 3 Step 1 index observability — 10-question smoke run

- Execution: `c8851372-0826-4981-b050-b0a8e6a67eee`
- Dataset: `cmv7zo6nw0007pa7t55mno068` at `2026-12-09T20:35:17.048000+00:00` (10 selected items)
- Pipeline recorded by run: `v2.28` (`pipeline-v2.28-921360ae`)
- Status: 10/10 completed; 0 failed; 0 evaluation failures; 0 missing correctness scores; 0 telemetry failures.
- The run used the documented one-off instruction-fingerprint bypass for v2.28. The released default is now v2.29.

Usefulness is classified per logical access: it must overlap a final cited passage and have correctness > 0.5. Latency sums are operation durations; they are not answer wall time and may include nested work.

## Table 1: per-index contribution and latency

| Index | Logical accesses | Distinct questions | Useful: new cited passages | Useful: repeated cited passages | Not useful under rule | Sum of logical access latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `entity_cards:/data/millennium/entity-cards/millennium_books_6ceed065d4141e932cac_entities_068793a427c6.json@local` | 22 | 10 | 0 | 0 | 22 | 0.086 s |
| `entity_fact_sources:/data/millennium/entities.jsonl` | 2 | 1 | 0 | 0 | 2 | 0.111 s |
| `passage_collection:millennium_books_6ceed065d4141e932cac` | 102 | 10 | 8 | 43 | 51 | 1.214 s |
| `passage_name_statistics:millennium_books_6ceed065d4141e932cac` | 33 | 10 | 0 | 0 | 33 | 0.276 s |
| `scene_collection:millennium_books_6ceed065d4141e932cac_scenes_d267667d8462` | 26 | 10 | 5 | 9 | 12 | 0.153 s |
| **All indexes** | **185** | **10 distinct questions** | **13** | **52** | **120** | **1.840 s** |

## Table 2: logical retrieval operations by exclusive method

| Logical access method | Operations | Sum of logical access latency | Example |
| --- | ---: | ---: | --- |
| `bm25_keyword_search` | 20 | 0.234 s | BM25 keyword query |
| `dense_passage_search` | 23 | 0.243 s | Dense passage-vector search |
| `dense_scene_search` | 10 | 0.089 s | Dense scene-vector search |
| `entity_card_artifact_read` | 12 | 0.038 s | Read selected entity-card artifact |
| `entity_card_lookup` | 11 | 0.122 s | Lookup entity/claim data in entity cards |
| `entity_fact_source_artifact_read` | 1 | 0.037 s | Read entity/fact source artifact |
| `name_statistics_lookup` | 33 | 0.276 s | Lookup derived name statistics |
| `passage_read` | 59 | 0.737 s | Passage ID/window/member read |
| `scene_member_lookup` | 16 | 0.064 s | Resolve scene/member passage data |
| **Total logical index accesses** | **185** | **1.840 s** | Each operation counted once |

## Table 3: physical Qdrant API requests

These requests are separate from logical accesses; do not add their counts or durations to Tables 1–2.

| Qdrant API method | Actual requests | Sum of request latency | Collection breakdown |
| --- | ---: | ---: | --- |
| `query_points` | 33 | 0.202 s | `millennium_books_6ceed065d4141e932cac`: 23; `millennium_books_6ceed065d4141e932cac_scenes_d267667d8462`: 10 |
| `retrieve` | 0 | 0.000 s | Not exercised |
| `scroll` | 28 | 0.394 s | `millennium_books_6ceed065d4141e932cac`: 12; `millennium_books_6ceed065d4141e932cac_scenes_d267667d8462`: 16 |
| **Total Qdrant API requests** | **61** | **0.596 s** | Physical requests only |

## Table 4: per-question rollup

| Question | Correctness score | Logical index accesses | Useful accesses | Not useful accesses | First cited evidence available |
| --- | ---: | ---: | ---: | ---: | --- |
| Q1: What Salander used when she was digging herself up? | 1.0 | 7 | 2 | 5 | +1.218 s |
| Q2: What is the importance of the ciggarrete case? | 1.0 | 29 | 16 | 13 | +4.821 s |
| Q3: Does Mikael have savior complex? | 1.0 | 27 | 15 | 12 | +0.355 s |
| Q4: Harriet flees to what country? | 1.0 | 11 | 6 | 5 | +0.063 s |
| Q5: According to Cecilia, what event changed Harriet greatly? | 0.0 | 31 | 0 | 31 | +0.065 s |
| Q6: Berger holds what position at Millennium? | 0.9 | 11 | 4 | 7 | +0.066 s |
| Q7: Did Salander and Mikael have affair? | 0.95 | 31 | 15 | 16 | +0.116 s |
| Q8: Who tried to shoot Mikael? | 0.5 | 19 | 0 | 19 | +5.703 s |
| Q9: Who gave the cigarette case to Salander? | 0.9 | 8 | 3 | 5 | +0.068 s |
| Q10: What is armageddon? | 0.9 | 11 | 4 | 7 | +0.335 s |
| **Total** | — | **185** | **65** | **120** | — |
