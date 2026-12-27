# Alienist teacher-index build

Released pipeline `v2.51` needs the same teacher-index contract on Alienist that it uses on Millennium: entity cards, extracted events, and hierarchical summaries. Teacher scenes were not published; `v2.51` keeps legacy scenes (`use_teacher_scenes=false`).

## KV freeze

| Field | Value |
|---|---|
| Slot | `data/thealienist/teacher-kv/qwen4-35b-a3b-corpus-slot0-nothink.bin` |
| Slot size | 4,347,410,440 bytes |
| Prompt SHA-256 | `9525c6f09f1ea4160f74103a54bd09c50d202f47f2a3bffd5c550d72d64b049f` |
| Corpus tokens | 248,884 |
| Prefill | 334.87 s |
| Restore check | 0.807 s |
| Thinking | off |

The Millennium slot `data/millennium/teacher-kv/qwen4-35b-a3b-corpus-slot0-nothink.bin` stayed 12,461,004,100 bytes.

## Quote-match gates

| Index | Matched / total | Rate | Gate |
|---|---:|---:|---:|
| Entity cards, pre-audit | 1751 / 1872 | 0.9354 | 0.90 |
| Entity cards, published after audit | 1753 / 1866 | 0.9394 | 0.90 |
| Timeline events | 33 / 34 | 0.9706 | 0.90 |
| Hierarchy summaries | 237 / 244 | 0.9713 | 0.90 |

Pass 1 produced a 99-entity roster. Pass 2 produced 99 cards. Timeline extraction produced 34 grounded events; the published catalog has 33 events with passage members.

## Full-book audit

Local `qwen4:35b-a3b` audit of `The Alienist`, thinking off, 22 batches, 1,983 items.

| Count | Value |
|---|---:|
| Findings | 71 |
| Quote-verified findings | 60 |
| Applied repairs | 59 |
| Skipped findings | 12 |

Cards and hierarchy changed. Timeline did not. The repaired cards were rebuilt as immutable artifact `ec2_9b831d6880bcfaa6d3cad879580c5f110c82f201916a1833439c480f2588f7d7`. The pre-audit artifact `ec2_3beaacb78d0ad67342aff5e9d39b8f6b33de2116534ab7a19f479074b17ebf7b` was left in place.

## Published contract

`data/thealienist/teacher-indexes/manifest.json`:

- `entity_index`: `ec2_9b831d6880bcfaa6d3cad879580c5f110c82f201916a1833439c480f2588f7d7`
- `events_file`: `timeline-events.json`
- `hierarchy_file`: `hierarchy.json`

Entity cards remain under `data/thealienist/entity-card-artifacts/builds/`.
