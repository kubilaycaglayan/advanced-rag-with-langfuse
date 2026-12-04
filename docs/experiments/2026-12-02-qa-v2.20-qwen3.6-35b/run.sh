#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../../.."

docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app python -m app.experiments \
    --dataset QA.csv \
    --dataset-version 2026-11-30T14:14:59.805000+00:00 \
    --pipeline v2.20 \
    --variant v2.20-qwen3.6-35b-qa \
    --settings docs/experiments/2026-12-02-qa-v2.20-qwen3.6-35b/settings.json \
    --cache-mode bypass
