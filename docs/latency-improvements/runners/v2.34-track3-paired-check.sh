#!/usr/bin/env bash
# Paired v2.34 Track 3 check: control vs untrained native 8B vs trained Q4_K_M 8B
# Stage 1: 5 frozen validation questions (v2.33-distill-r1-validation-five-live)
# Stage 2: 36 held-out questions (QA.csv)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$REPO_ROOT"

DISTILL_DIR="${DISTILL_DIR:-/home/ubuntu/dev/train-llms/rag-distill}"
RUN_STAMP="${RUN_STAMP:-$(date -u +%Y%m%dT%H%M%SZ)}"
OUT_DIR="$DISTILL_DIR/v234-track3-check-$RUN_STAMP"
OLLAMA_UNIT="mill-234-track3-check"
AGENT_URL="http://127.0.0.1:11439"

mkdir -p "$OUT_DIR"
LOG="$OUT_DIR/run.log"

log() {
    printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"
}

cleanup() {
    local status=$?
    log "Stopping isolated Ollama unit $OLLAMA_UNIT (exit=$status)"
    sudo -n systemctl stop "$OLLAMA_UNIT" 2>/dev/null || true
    exit "$status"
}
trap cleanup EXIT

log "Starting v2.34 Track 3 paired check in $OUT_DIR"

# Ensure no stale experimental Ollama is occupying port 11439
sudo -n systemctl stop "$OLLAMA_UNIT" 2>/dev/null || true
sudo -n systemd-run --unit="$OLLAMA_UNIT" --collect --uid=ollama --gid=ollama \
    --setenv=OLLAMA_HOST=127.0.0.1:11439 \
    --setenv=OLLAMA_CONTEXT_LENGTH=8192 \
    --setenv=OLLAMA_VULKAN=0 \
    --setenv=OLLAMA_MAX_LOADED_MODELS=2 \
    --setenv=OLLAMA_NO_CLOUD=1 \
    --setenv=OLLAMA_NOPRUNE=1 \
    /usr/local/bin/ollama serve

for _ in $(seq 1 30); do
    if curl -sf "$AGENT_URL/api/tags" >/dev/null; then
        break
    fi
    sleep 1
done
curl -sf "$AGENT_URL/api/tags" >/dev/null
log "Isolated Ollama ready at $AGENT_URL"

unload_agent() {
    local model=$1
    OLLAMA_HOST="$AGENT_URL" ollama stop "$model" >/dev/null 2>&1 || true
    sleep 1
}

run_arm() {
    local dataset=$1
    local version=$2
    local variant=$3
    local model=$4
    local settings=${5:-}

    local extra=()
    if [[ -n "$settings" ]]; then
        extra+=(--settings "$settings")
    fi

    log "START variant=$variant dataset=$dataset model=$model"
    DISTILL_DIR="$DISTILL_DIR" bash scripts/distillation/app.sh -m scripts.distillation.benchmark \
        --pipeline v2.34 \
        --dataset "$dataset" \
        --dataset-version "$version" \
        --variant "$variant" \
        "${extra[@]}" \
        > "$OUT_DIR/${variant}.json" 2> "$OUT_DIR/${variant}.err.log"
    unload_agent "$model"
    log "DONE  variant=$variant"
}

VAL5_DATASET="v2.33-distill-r1-validation-five-live"
VAL5_VERSION="2026-12-22T19:30:08.074000+00:00"
QA_DATASET="QA.csv"
QA_VERSION="2026-12-09T20:35:17.048000+00:00"

NATIVE_8B_CFG="docs/latency-improvements/configs/v2.33-distill-native-baseline-8b.json"
TRAINED_Q4_CFG="docs/latency-improvements/configs/v2.33-distill-r1-q4km.json"

# Stage 1: 5 validation questions
run_arm "$VAL5_DATASET" "$VAL5_VERSION" "v234-track3-val5-control-qwen4-35b-a3b" "qwen4:35b-a3b" ""
run_arm "$VAL5_DATASET" "$VAL5_VERSION" "v234-track3-val5-untrained-native-8b" "qwen3-8b:v2.33-native-baseline-q4km" "$NATIVE_8B_CFG"
run_arm "$VAL5_DATASET" "$VAL5_VERSION" "v234-track3-val5-trained-q4km-8b" "qwen3-8b:v2.33-distill-zeroprose-q4km" "$TRAINED_Q4_CFG"

# Stage 2: 36 held-out QA.csv questions
run_arm "$QA_DATASET" "$QA_VERSION" "v234-track3-qa36-control-qwen4-35b-a3b" "qwen4:35b-a3b" ""
run_arm "$QA_DATASET" "$QA_VERSION" "v234-track3-qa36-untrained-native-8b" "qwen3-8b:v2.33-native-baseline-q4km" "$NATIVE_8B_CFG"
run_arm "$QA_DATASET" "$QA_VERSION" "v234-track3-qa36-trained-q4km-8b" "qwen3-8b:v2.33-distill-zeroprose-q4km" "$TRAINED_Q4_CFG"

log "ALL 6 RUNS COMPLETED SUCCESSFULLY"
