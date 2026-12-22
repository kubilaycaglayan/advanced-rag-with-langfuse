# v2.34 full validation and adoption

All four pinned datasets were evaluated on the smoke-tested v2.34 draft before promotion. The user subsequently authorized release, default selection, and deployment of Oracle. No model, retrieval, prompt, or finalization behavior was changed during promotion.

| Dataset | Items | Correctness | Citation support | Mean latency | Failures (item/evaluation/telemetry) |
|---|---:|---:|---:|---:|---|
| QA.csv | 36/36 | 0.8972 | 0.7778 | 10.44s | 0/0/0 |
| Additional Questions | 11/11 | 0.7379 | 0.8182 | 17.05s | 0/0/0 |
| set3 | 15/15 | 0.9575 | 0.7333 | 16.57s | 0/0/0 |
| right-set-3 | 28/28 | 0.9381 | 0.7143 | 13.67s | 0/0/0 |
| **All datasets** | **90/90** | **0.9005** | **0.7556** | **13.28s** | **0/0/0** |

Each dataset had an excluded one-question warm-up. Answer and intermediate caches were bypassed. The existing sequential experiment runner and managed `answer_correctness_v2` / `citation_support_v1` evaluators were used. `snapshots.json` pins all item IDs, dataset versions, and the measured source manifest. `run.log` records per-item completion; `summary.json` contains aggregate and per-item metrics. Warm-ups are excluded from all totals.

There was 1 abstention and 14 answers with automatic correctness below 0.90. These are completed executions, not a claim that every answer is correct. The Additional Questions set has the lowest score (0.7379); its answer completeness remains a limitation. Citation judge false negatives found in the earlier smoke test also limit score interpretation. Raw scores are preserved without rescoring. No fresh matched 90-question baseline was requested or run, so this report does not claim a causal quality or performance improvement.

## Registered runs

| Dataset | Execution ID | Langfuse |
|---|---|---|
| QA.csv | `42bebcee-78fe-49cd-a1f6-036e86c6cafd` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/ed8b585294a30397) |
| Additional Questions | `968d8f49-68db-4efd-89a0-6ba557a8c25f` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmv892lbn0005mj7u0q074bua/runs/3d6aaa4056fcd264) |
| set3 | `fa3b6706-2df7-4d54-b06b-45630b0bccc9` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/ceec1852a2982557) |
| right-set-3 | `ca64531c-774a-4a58-a286-66d8e3c2e22a` | [run](http://127.0.0.1:28420/project/millenium/datasets/cmvcgsorw0005mj7tu0turtdo/runs/b107a34ecd28d29a) |

Full results and manifests: `data/millennium/executions/<execution_id>/results.json` and `manifest.json`. They retain complete answers, evidence, evaluations, trace IDs, source identity, and effective settings.

## Promotion

The released definition is the tested draft definition with status changed to `released` and release notes updated. `pipelines.sha256` adds only the v2.34 seal; all earlier seals remain unchanged. `pipelines.md` selects v2.34 as default. Oracle’s Express request pin is updated from v2.33 to v2.34 for both ordinary and streamed questions. The generated settings reference and default-version tests are updated.

Release checks pass: 166 Python agent, graph, settings, catalog, and API tests; 15 frontend server tests; and 22 UI tests. Exact equality between the tested draft fingerprint and the new release seal was verified, as were all unchanged earlier release seals.

## Deployment verification

`app` and `frontend` images were rebuilt from release commit `b5c63329100a4e34c45cd429963123e1e5e75fd9` and deployed via `docker compose up -d --no-deps app frontend`. Full verification output and prior image digests are recorded in `deployment.json`.

- **Running images**: `app` `sha256:c691a3eccf0fbdb824f156bd7bd119b1707c065bf2588fe82f6c44ded64991c0`, `frontend` `sha256:3fd15e7160ff2cc8f4e652d4a49f70b19286e6c5d557802d7915aaa2710e0537`
- **Container default resolver**: `v2.34` (`released`, `pipeline-v2.34-d01313ae`, `GIT_REVISION=b5c63329100a4e34c45cd429963123e1e5e75fd9`, `full_evidence_finalization=true`, `tool_free_budget_answer=true`)
- **Service health & assets**: `/health` returned `ok` (`qdrant: ok`), Oracle `/` and `/assets/index-Eb8kvY8c.js` returned HTTP `200`, `frontend` `server/questions.js` pins `pipeline: 'v2.34'`, and `app`, `frontend`, and `cloudflared` logs are clean.
- **Live API default (`/ask`, no override)**: returned `pipeline-v2.34-d01313ae` (`status: released`, `pipeline_derived: false`, trace `d2493064f31d742365f2d1ab8de8f78a`)
- **Live Oracle ordinary (`/api/ask`)**: returned `pipeline-v2.34-d01313ae` (trace `74a8e807b9fb489937e6b36ae7aef32c`, `2.53s`)
- **Live Oracle streaming (`/api/ask`, NDJSON)**: returned `pipeline-v2.34-d01313ae` (trace `c76851b714579f53ae2e49d7798a1632`, `5.27s`, 110 events across `status`, `token`, `done`)

## Reproducing the pre-promotion run

The retained runner requires a draft and the exact smoke-tested source. Use a checkout before promotion (the measured source is recorded in `snapshots.json`), from the repository root:

```bash
docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app env PYTHONPATH=/workspace python -u \
  docs/experiments/2026-12-22-v2.34-full-validation/run_validation.py \
  --pipeline v2.34 --dataset QA.csv --dataset "Additional Questions" \
  --dataset set3 --dataset right-set-3 --expected-total 90 \
  --expected-source 66a3cfef3ba419af2abab4d3400a90348acb35d50182aaf0824b565c9e6e45db
```
