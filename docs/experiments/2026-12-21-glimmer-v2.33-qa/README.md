# Glimmer on QA.csv with pipeline v2.33

Run on 2026-12-21 against the pinned QA.csv snapshot at `2026-12-09T20:35:17.048000+00:00` (36 items). The Ollama agent used `muse-glimmer-1.5:latest` with thinking disabled. The experiment used the repository runner with refreshed answer caches and recorded telemetry in Langfuse.

| Run | Items completed | Correctness mean | Citation support mean | Wall time |
| --- | ---: | ---: | ---: | ---: |
| First-question baseline, qwen4:35b-a3b | 1/1 | 1.0000 | 1.0000 | 35.65 s |
| First-question Glimmer | 1/1 | 1.0000 | 0.5000 | 33.71 s |
| Full QA.csv Glimmer | 36/36 | 0.9488 | 0.7222 | 19 min 59 s |

The full run recorded zero failed items, zero evaluation failures, zero missing correctness scores, and zero telemetry failures. The first-question wall times include setup and evaluation, so they are not isolated model latency measurements.

Results are in `baseline-first.json`, `glimmer-first.json`, and `glimmer-full.json`. The settings override is in `settings.json`. Full-run execution ID is `69e6e2fd-9ff7-485f-a675-33c44ace5b41`.
