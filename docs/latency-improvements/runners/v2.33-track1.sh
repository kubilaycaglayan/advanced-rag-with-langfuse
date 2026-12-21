#!/usr/bin/env bash
# Run one v2.33 gate against an already configured experimental Ollama.
# Supply --dataset, --dataset-version, --variant and any --item-id / --settings arguments.
set -euo pipefail

agent=${TRACK1_AGENT_URL:-http://127.0.0.1:11439}
judge=${TRACK1_JUDGE_URL:-http://127.0.0.1:11434}

warm() {
    local url=$1 model=$2 context=$3
    curl --fail --silent --show-error --max-time 150 "$url/api/chat" \
        -d "{\"model\":\"$model\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}],\"stream\":false,\"keep_alive\":\"30m\",\"options\":{\"num_ctx\":$context,\"num_predict\":1,\"temperature\":0}}" >&2
    echo >&2
    OLLAMA_HOST="$url" ollama ps >&2
}

warm "$agent" qwen4:35b-a3b 16384
warm "$judge" qwen3:8b 8192

docker compose run --no-deps --rm -T \
    -v "$PWD:/workspace" \
    -v "$(command -v git):/usr/local/bin/git:ro" \
    -w /workspace \
    -e GIT_CONFIG_COUNT=1 \
    -e GIT_CONFIG_KEY_0=safe.directory \
    -e GIT_CONFIG_VALUE_0=/workspace \
    -e HF_HUB_OFFLINE=1 \
    -e OLLAMA_URL="$agent" -e EVALUATOR_OLLAMA_URL="$judge" \
    app python - "$@" --pipeline v2.33 --cache-mode bypass \
    --correctness-evaluator answer_correctness_v2 <<'PY'
import argparse
import json
import sys
from pathlib import Path

from app.experiments.cli import cli
from app.models.retrieval import embedder, initial_reranking, reranker, retrieval_runtime
from app.pipelines.resolver import resolve

# Warm the same in-process model instances used by the experiment task.
parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--settings", "--config", type=Path)
args, _ = parser.parse_known_args()
run = resolve("v2.33", json.loads(args.settings.read_text()) if args.settings else {})
embedding = run.config.embedding_model
ranking = run.config.reranker_model
with retrieval_runtime(onnx=run.config.onnx_retrieval_runtime):
    embedder(embedding.name, embedding.revision).encode(
        "warm up", normalize_embeddings=True, show_progress_bar=False
    )
    pairs = [("warm up", "warm up")] * 30
    reranker(ranking.name, ranking.revision, quantized=True).predict(pairs, show_progress_bar=False)
    if run.config.onnx_retrieval_runtime == "prefill":
        with initial_reranking():
            reranker(ranking.name, ranking.revision, quantized=True).predict(pairs, show_progress_bar=False)
print("CPU models ready", run.pipeline_id, file=sys.stderr)
sys.exit(cli())
PY
