#!/usr/bin/env bash
set -euo pipefail

case "${1:-}" in
  set3)
    dataset=set3
    version=2026-11-30T14:14:59.843000+00:00
    variant=v2.20-qwen3.6-35b-set3
    ;;
  right-set-3)
    dataset=right-set-3
    version=2026-11-30T14:23:35.216000+00:00
    variant=v2.20-qwen3.6-35b-right-set-3
    ;;
  additional)
    dataset='Additional Questions'
    version=2026-11-30T11:07:56.984000+00:00
    variant=v2.20-qwen3.6-35b-additional
    ;;
  *)
    echo "Usage: $0 {set3|right-set-3|additional}" >&2
    exit 2
    ;;
esac

cd "$(dirname "$0")/../../.."

docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app python -m app.experiments \
    --dataset "$dataset" \
    --dataset-version "$version" \
    --pipeline v2.20 \
    --variant "$variant" \
    --settings docs/experiments/2026-12-02-v2.20-qwen3.6-35b-remaining/settings.json \
    --cache-mode bypass
