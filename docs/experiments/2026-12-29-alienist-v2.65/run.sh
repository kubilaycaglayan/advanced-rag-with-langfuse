#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../../.."

docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e PYTHONPATH=/workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app-thealienist python docs/experiments/2026-12-29-alienist-v2.65/run.py "$@"
