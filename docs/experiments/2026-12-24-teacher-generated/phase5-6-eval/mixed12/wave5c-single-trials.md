# Wave 5c — isolated 35B speed trials

Baseline item `09543843-b857-5bcd-ac6c-428ac4eb6501` on committed v2.54 mixed12:
correctness `1.0`, citation support `1.0`, latency `17.04s`. Each trial used the evaluation warm-up before the target item and ran alone on the GPU.

| Draft | Single change from v2.54 | Correctness | Citation | Latency | Decision |
| --- | --- | ---: | ---: | ---: | --- |
| `v2.56` | `max_turns: 3 -> 2` | `0.0` | `1.0` | `11.60s` | **Reject**; do not expand to mixed12 |
| `v2.57` | `num_predict: 550 -> 450` | `0.5` | `1.0` | `11.93s` | **Reject**; do not expand to mixed12 |

Both isolated trials reduced latency but failed the correctness gate. Wave 5c is stopped: no mixed12 expansion and no Full-90 run. The committed v2.54 remains the current 35B candidate at `0.909` correctness, `0.750` citation, and `10.38s` mean latency.
