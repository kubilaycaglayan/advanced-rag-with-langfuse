# Wave 5c — isolated 35B speed trials

Baseline item `09543843-b857-5bcd-ac6c-428ac4eb6501` on committed v2.54 mixed12:
correctness `1.0`, citation support `1.0`, latency `17.04s`. Each trial used the evaluation warm-up before the target item and ran alone on the GPU.

| Draft | Single change from v2.54 | Correctness | Citation | Latency | Decision |
| --- | --- | ---: | ---: | ---: | --- |
| `v2.56` | `max_turns: 3 -> 2` | `0.0` | `1.0` | `11.60s` | **Reject**; do not expand to mixed12 |

The two-turn ceiling reduced latency but caused a correctness collapse. The next isolated opportunity preserves three turns and tests only a smaller output budget.
