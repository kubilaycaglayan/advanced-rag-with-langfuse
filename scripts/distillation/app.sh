#!/usr/bin/env bash
# Run from the repository root. The dedicated Ollama instance keeps the 16K
# agent context independent of the 8K judge, including when both use one tag.
set -euo pipefail

options=()
if [[ -n "${CORPUS_ID:-}" && -f ".env.$CORPUS_ID" ]]; then
    options+=(--env-from-file ".env.$CORPUS_ID")
fi
if [[ -n "${DISTILL_DIR:-}" ]]; then
    options+=(-v "${DISTILL_DIR:?}:/distill")
fi

exec docker compose run --no-deps --rm -T \
    -v "$PWD:/workspace" \
    -v "$(command -v git):/usr/local/bin/git:ro" \
    -w /workspace \
    -e GIT_CONFIG_COUNT=1 \
    -e GIT_CONFIG_KEY_0=safe.directory \
    -e GIT_CONFIG_VALUE_0=/workspace \
    -e HF_HUB_OFFLINE=1 \
    -e OLLAMA_URL=http://127.0.0.1:11439 \
    -e EVALUATOR_OLLAMA_URL=http://127.0.0.1:11434 \
    -e LANGFUSE_BASE_URL=http://127.0.0.1:28420 \
    "${options[@]}" app python -u "$@"
