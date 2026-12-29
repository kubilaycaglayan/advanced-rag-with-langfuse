"""Prepared Alienist set-1 experiment for released default pipeline v2.65 (qwen4:35b-a3b).

Inert without --start: validates Alienist resolution and prints the plan without
warming models, touching Langfuse runs, or writing to Redis.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import uuid
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

PIPELINE_VERSION = "v2.65"
EXPECTED_AGENT_MODEL = "qwen4:35b-a3b"
EXPECTED_AGENT_PROVIDER = "ollama"
EXPECTED_CORPUS_ID = "thealienist"
DATASET_NAME = "set-1"
DATASET_VERSION = "2026-10-22T08:23:48.493000+00:00"
VARIANT_LABEL = "qwen4--v2.65--frozen-baseline--set-1"
CACHE_MODE = "bypass"
CORRECTNESS_EVALUATOR = "answer_correctness_v2"
APPROVAL_GATE_MIN_CORRECTNESS = 0.90
WARMUP_QUESTION = "Who is Laszlo Kreizler?"
STRIPPED_CACHE_KEYS = frozenset({
    "index_access_events",
    "qdrant_requests",
    "metrics_completeness_errors",
})


def _resolve_and_verify():
    from app.pipelines.catalog import load_catalog
    from app.pipelines.resolver import resolve

    catalog = load_catalog()
    if catalog.default != PIPELINE_VERSION:
        raise RuntimeError(
            f"Catalog default is {catalog.default!r}, expected {PIPELINE_VERSION!r}"
        )
    resolved = resolve(PIPELINE_VERSION, {})
    if resolved.corpus_id != EXPECTED_CORPUS_ID:
        raise RuntimeError(
            f"Expected corpus_id {EXPECTED_CORPUS_ID!r}, got {resolved.corpus_id!r}"
        )
    if resolved.derived:
        raise RuntimeError(f"{PIPELINE_VERSION} resolved as derived unexpectedly")
    if resolved.agent_settings.provider != EXPECTED_AGENT_PROVIDER:
        raise RuntimeError(
            f"Expected provider {EXPECTED_AGENT_PROVIDER!r}, got {resolved.agent_settings.provider!r}"
        )
    if resolved.agent_settings.model != EXPECTED_AGENT_MODEL:
        raise RuntimeError(
            f"Expected model {EXPECTED_AGENT_MODEL!r}, got {resolved.agent_settings.model!r}"
        )
    return resolved


def _warm_ollama_chat(base_url: str, model: str, num_ctx: int) -> float:
    import requests

    started = time.perf_counter()
    response = requests.post(
        f"{base_url.rstrip('/')}/api/chat",
        json={
            "model": model,
            "messages": [{"role": "user", "content": "Reply with OK."}],
            "stream": False,
            "think": False,
            "keep_alive": "30m",
            "options": {"num_ctx": num_ctx, "temperature": 0.0, "num_predict": 8},
        },
        timeout=(10, 300),
    )
    response.raise_for_status()
    return round(time.perf_counter() - started, 3)


def _check_ollama_ps(base_url: str) -> list[dict[str, Any]]:
    import requests

    response = requests.get(f"{base_url.rstrip('/')}/api/ps", timeout=(5, 20))
    response.raise_for_status()
    return [
        {
            "name": entry.get("name"),
            "context_length": entry.get("context_length"),
            "size_vram": entry.get("size_vram"),
        }
        for entry in (response.json().get("models") or [])
    ]


def _warmup(resolved) -> dict[str, Any]:
    from app.answering.execution import execute_question
    from app.cache.similarity import build_semantic_context
    from app.indexing.passages import validate_index

    ollama_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    eval_ollama_url = (os.getenv("EVALUATOR_OLLAMA_URL") or ollama_url).rstrip("/")
    evaluator_model = os.getenv("EVALUATOR_MODEL", "qwen3:8b")

    agent_seconds = _warm_ollama_chat(
        ollama_url,
        resolved.agent_settings.model,
        resolved.agent_settings.context_length,
    )
    evaluator_seconds = _warm_ollama_chat(eval_ollama_url, evaluator_model, 8192)

    retrieval_started = time.perf_counter()
    collection = resolved.index["collection"]
    validate_index(collection, resolved.config)
    build_semantic_context(resolved, collection)
    retrieval_seconds = round(time.perf_counter() - retrieval_started, 3)

    pass_started = time.perf_counter()
    execute_question(WARMUP_QUESTION, resolved, collection)
    pass_seconds = round(time.perf_counter() - pass_started, 3)

    ps_models = _check_ollama_ps(ollama_url)
    loaded_names = {m.get("name") for m in ps_models}
    if resolved.agent_settings.model not in loaded_names:
        raise RuntimeError(
            f"{resolved.agent_settings.model!r} is not resident in Ollama /api/ps after warm-up: {ps_models}"
        )
    return {
        "warmup_question": WARMUP_QUESTION,
        "agent_model_seconds": agent_seconds,
        "evaluator_model_seconds": evaluator_seconds,
        "retrieval_and_semantic_seconds": retrieval_seconds,
        "end_to_end_pass_seconds": pass_seconds,
        "ollama_ps": ps_models,
    }


def _refresh_gated_cache(resolved, result: dict[str, Any]) -> dict[str, Any]:
    from app.answering.cache_identity import answer_cache_identity
    from app.cache import answers as answer_cache
    from app.cache.similarity import build_semantic_context

    if result.get("status") != "completed" or any(
        int(result.get(k) or 0) != 0
        for k in ("failed_item_count", "evaluation_failure_count", "telemetry_failure_count")
    ):
        return {
            "refreshed": False,
            "reason": "run-level health gate failed",
            "approved_written": 0,
            "skipped_below_gate": 0,
            "write_failures": 0,
        }

    collection = resolved.index["collection"]
    semantic_context = build_semantic_context(resolved, collection)
    written = skipped = failed = 0
    for row in result.get("item_results") or []:
        out = row.get("output")
        score = row.get("correctness_score")
        if (
            row.get("failed")
            or not isinstance(out, dict)
            or not isinstance(out.get("question"), str)
            or not isinstance(out.get("answer"), str)
            or not out["answer"].strip()
            or score is None
            or float(score) < APPROVAL_GATE_MIN_CORRECTNESS
        ):
            skipped += 1
            continue
        scope = answer_cache_identity(str(out["question"]), resolved, collection)
        clean_payload = {k: v for k, v in out.items() if k not in STRIPPED_CACHE_KEYS}
        if answer_cache.store_approved(
            scope,
            clean_payload,
            trace_id=row.get("trace_id"),
            approval_source="correctness",
            correctness_score=float(score),
            semantic_context=semantic_context,
        ):
            written += 1
        else:
            failed += 1
    return {
        "refreshed": failed == 0,
        "gate_min_correctness": APPROVAL_GATE_MIN_CORRECTNESS,
        "pipeline_id": resolved.pipeline_id,
        "approved_written": written,
        "skipped_below_gate": skipped,
        "write_failures": failed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Alienist set-1 v2.65 runner.")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--variant", default=VARIANT_LABEL)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "summary.json",
    )
    args = parser.parse_args()

    resolved = _resolve_and_verify()
    plan = {
        "status": "prepared_only" if not args.start else "starting",
        "corpus_id": resolved.corpus_id,
        "pipeline": resolved.version,
        "pipeline_id": resolved.pipeline_id,
        "pipeline_derived": resolved.derived,
        "agent_provider": resolved.agent_settings.provider,
        "agent_model": resolved.agent_settings.model,
        "dataset_name": DATASET_NAME,
        "dataset_version": DATASET_VERSION,
        "variant_label": args.variant,
        "cache_mode": CACHE_MODE,
        "correctness_evaluator": CORRECTNESS_EVALUATOR,
        "collection": resolved.index["collection"],
    }
    if not args.start:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return 0

    from app.experiments.execution import execute_execution
    from app.experiments.store import enqueue
    from app.storage import initialize

    initialize()
    warmup_info = _warmup(resolved)
    print(f"WARMUP DONE {json.dumps(warmup_info, ensure_ascii=False)}", flush=True)

    execution_id = str(uuid.uuid4())
    payload = {
        "dataset_name": DATASET_NAME,
        "dataset_version": DATASET_VERSION,
        "pipeline": PIPELINE_VERSION,
        "variant_label": args.variant,
        "settings": {},
        "item_ids": None,
        "cache_mode": CACHE_MODE,
        "cache_layers": None,
        "correctness_evaluator": CORRECTNESS_EVALUATOR,
    }
    print(f"START dataset={DATASET_NAME!r} execution_id={execution_id} cache_mode={CACHE_MODE}", flush=True)
    enqueue(execution_id, payload, None)
    result = execute_execution(execution_id)
    cache_refresh = _refresh_gated_cache(resolved, result)

    summary = {
        **plan,
        "status": "completed" if cache_refresh.get("refreshed") else "completed_with_gate_warnings",
        "warmup": warmup_info,
        "execution": {
            "execution_id": result.get("execution_id"),
            "status": result.get("status"),
            "dataset_item_count": result.get("dataset_item_count"),
            "completed_item_count": result.get("completed_item_count"),
            "failed_item_count": result.get("failed_item_count"),
            "evaluation_failure_count": result.get("evaluation_failure_count"),
            "telemetry_failure_count": result.get("telemetry_failure_count"),
            "scores": result.get("scores"),
            "ttft": result.get("ttft"),
            "throughput": result.get("throughput"),
            "agent_usage": result.get("agent_usage"),
            "dataset_run_url": result.get("dataset_run_url"),
        },
        "post_run_cache_refresh_result": cache_refresh,
    }
    args.output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)
    return 0 if cache_refresh.get("refreshed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
