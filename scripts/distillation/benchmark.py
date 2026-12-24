"""Warm and measure one local v2.33 evaluation using the normal experiment CLI."""
import argparse
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import requests

from app.experiments.cli import cli
from app.models import agent
from app.models.retrieval import embedder, reranker
from app.pipelines.resolver import resolve
from scripts.distillation.provider_trace import full_provider_traces


def warm(url, model, context):
    response = requests.post(url + "/api/chat", json={
        "model": model, "messages": [{"role": "user", "content": "hi"}],
        "think": False, "stream": False, "keep_alive": "30m",
        "options": {"num_ctx": context, "num_predict": 1, "temperature": 0},
    }, timeout=(5, 150))
    response.raise_for_status()
    status = requests.get(url + "/api/ps", timeout=10)
    status.raise_for_status()
    loaded = next(m for m in status.json()["models"] if m["name"] == model)
    if loaded["context_length"] != context or loaded["size_vram"] < loaded["size"]:
        raise RuntimeError(f"Unexpected context or GPU placement for {model}")
    print(f"Warmed {model} at {url}, context {context}", file=sys.stderr)


def warm_pipeline(run):
    settings = run.agent_settings
    if settings.provider != "ollama" or settings.think:
        raise ValueError("Expected a local non-thinking agent")
    warm(os.environ["OLLAMA_URL"], settings.model, settings.context_length)
    warm(os.environ["EVALUATOR_OLLAMA_URL"], "qwen3:8b", 8192)
    embedding = run.config.embedding_model
    ranking = run.config.reranker_model
    embedder(embedding.name, embedding.revision).encode(
        "warm up", normalize_embeddings=True, show_progress_bar=False
    )
    pairs = [("warm up", "warm up")] * 30
    reranker(ranking.name, ranking.revision, quantized=True).predict(pairs, show_progress_bar=False)
    print(f"CPU models ready for {run.pipeline_id}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--settings", "--config", type=Path)
    parser.add_argument("--pipeline", default="v2.33")
    args, _ = parser.parse_known_args()
    run = resolve(args.pipeline, json.loads(args.settings.read_text()) if args.settings else {})
    warm_pipeline(run)
    if not any(arg == "--pipeline" or arg.startswith("--pipeline=") for arg in sys.argv[1:]):
        sys.argv.extend(["--pipeline", args.pipeline])
    sys.argv.extend(["--cache-mode", "bypass",
                     "--correctness-evaluator", "answer_correctness_v2"])
    record = agent._record_agent_usage

    def with_metrics(state, reply, purpose):
        detail = record(state, reply, purpose)
        message = reply.get("message") or {}
        detail["prompt_eval_cached_count"] = reply.get("prompt_eval_cached_count")
        detail["tool_call_count"] = len(message.get("tool_calls") or [])
        detail["has_prose"] = bool((message.get("content") or "").strip())
        return detail

    # Only extend the call details returned by this one-off experiment process.
    with patch.object(agent, "_record_agent_usage", with_metrics), full_provider_traces():
        return cli()


if __name__ == "__main__":
    sys.exit(main())
