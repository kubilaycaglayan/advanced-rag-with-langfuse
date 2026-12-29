"""Prepared four-dataset experiment for released default pipeline v2.65 (qwen4:35b-a3b).

Inert without --start: validates configuration and prints the experiment plan
without warming models, touching Langfuse runs, or writing to Redis.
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
CACHE_MODE = "bypass"
CORRECTNESS_EVALUATOR = "answer_correctness_v2"
APPROVAL_GATE_MIN_CORRECTNESS = 0.90

DATASETS: tuple[dict[str, Any], ...] = (
    {
        "dataset_name": "QA.csv",
        "dataset_version": "2026-12-09T20:35:17.048000+00:00",
        "variant_label": "qwen4--v2.65--frozen-baseline--qa",
        "expected_items": 36,
    },
    {
        "dataset_name": "Additional Questions",
        "dataset_version": "2026-11-30T11:07:56.984000+00:00",
        "variant_label": "qwen4--v2.65--frozen-baseline--additional",
        "expected_items": 11,
    },
    {
        "dataset_name": "set3",
        "dataset_version": "2026-11-30T14:14:59.843000+00:00",
        "variant_label": "qwen4--v2.65--frozen-baseline--set3",
        "expected_items": 15,
    },
    {
        "dataset_name": "right-set-3",
        "dataset_version": "2026-11-30T14:23:35.216000+00:00",
        "variant_label": "qwen4--v2.65--frozen-baseline--right-set-3",
        "expected_items": 28,
    },
)

WARMUP_QUESTION = "Who is Lisbeth Salander's father?"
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
        "agent_model_seconds": agent_seconds,
        "evaluator_model_seconds": evaluator_seconds,
        "retrieval_and_semantic_seconds": retrieval_seconds,
        "end_to_end_pass_seconds": pass_seconds,
        "ollama_ps": ps_models,
    }


def _run_datasets() -> list[dict[str, Any]]:
    from app.experiments.execution import execute_execution
    from app.experiments.store import enqueue

    results: list[dict[str, Any]] = []
    for spec in DATASETS:
        execution_id = str(uuid.uuid4())
        payload = {
            "dataset_name": spec["dataset_name"],
            "dataset_version": spec["dataset_version"],
            "pipeline": PIPELINE_VERSION,
            "variant_label": spec["variant_label"],
            "settings": {},
            "item_ids": None,
            "cache_mode": CACHE_MODE,
            "cache_layers": None,
            "correctness_evaluator": CORRECTNESS_EVALUATOR,
        }
        print(
            f"START dataset={spec['dataset_name']!r} execution_id={execution_id} cache_mode={CACHE_MODE}",
            flush=True,
        )
        enqueue(execution_id, payload, None)
        result = execute_execution(execution_id)
        results.append(result)
        corr = ((result.get("scores") or {}).get(CORRECTNESS_EVALUATOR) or {}).get("mean")
        cit = ((result.get("scores") or {}).get("citation_support_v1") or {}).get("mean")
        print(
            f"DONE  dataset={spec['dataset_name']!r} status={result.get('status')} "
            f"items={result.get('completed_item_count')}/{result.get('dataset_item_count')} "
            f"corr={corr} cit={cit} url={result.get('dataset_run_url')}",
            flush=True,
        )
    return results


def _refresh_gated_cache(resolved, results: list[dict[str, Any]]) -> dict[str, Any]:
    from app.answering.cache_identity import answer_cache_identity
    from app.cache import answers as answer_cache
    from app.cache.similarity import build_semantic_context

    run_failures = [
        {
            "execution_id": r.get("execution_id"),
            "status": r.get("status"),
            "failed_item_count": r.get("failed_item_count"),
            "evaluation_failure_count": r.get("evaluation_failure_count"),
            "telemetry_failure_count": r.get("telemetry_failure_count"),
        }
        for r in results
        if r.get("status") != "completed"
        or any(
            int(r.get(k) or 0) != 0
            for k in ("failed_item_count", "evaluation_failure_count", "telemetry_failure_count")
        )
    ]
    if run_failures:
        return {
            "refreshed": False,
            "reason": "run-level health gate failed",
            "run_failures": run_failures,
            "approved_written": 0,
            "skipped_below_gate": 0,
            "write_failures": 0,
        }

    collection = resolved.index["collection"]
    semantic_context = build_semantic_context(resolved, collection)
    approved_written = 0
    skipped_below_gate = 0
    write_failures = 0
    by_dataset: list[dict[str, Any]] = []

    for spec, result in zip(DATASETS, results):
        ds_written = 0
        ds_skipped = 0
        ds_failed = 0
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
                ds_skipped += 1
                continue
            scope = answer_cache_identity(str(out["question"]), resolved, collection)
            clean_payload = {
                k: v for k, v in out.items() if k not in STRIPPED_CACHE_KEYS
            }
            stored = answer_cache.store_approved(
                scope,
                clean_payload,
                trace_id=row.get("trace_id"),
                approval_source="correctness",
                correctness_score=float(score),
                semantic_context=semantic_context,
            )
            if stored:
                ds_written += 1
            else:
                ds_failed += 1
        approved_written += ds_written
        skipped_below_gate += ds_skipped
        write_failures += ds_failed
        by_dataset.append(
            {
                "dataset_name": spec["dataset_name"],
                "approved_written": ds_written,
                "skipped_below_gate": ds_skipped,
                "write_failures": ds_failed,
            }
        )

    return {
        "refreshed": write_failures == 0,
        "gate_min_correctness": APPROVAL_GATE_MIN_CORRECTNESS,
        "pipeline_id": resolved.pipeline_id,
        "approved_written": approved_written,
        "skipped_below_gate": skipped_below_gate,
        "write_failures": write_failures,
        "by_dataset": by_dataset,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepared 4-dataset v2.65 (qwen4:35b-a3b) experiment runner."
    )
    parser.add_argument(
        "--start",
        action="store_true",
        help="Required to warm models, execute all 4 datasets, and refresh gated cache entries.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "summary.json",
        help="Path to write the JSON run summary when --start is passed.",
    )
    args = parser.parse_args()

    resolved = _resolve_and_verify()
    plan = {
        "status": "prepared_only" if not args.start else "starting",
        "pipeline": resolved.version,
        "pipeline_id": resolved.pipeline_id,
        "pipeline_derived": resolved.derived,
        "agent_provider": resolved.agent_settings.provider,
        "agent_model": resolved.agent_settings.model,
        "agent_context_length": resolved.agent_settings.context_length,
        "agent_think": resolved.agent_settings.think,
        "cache_mode": CACHE_MODE,
        "post_run_cache_refresh": {
            "enabled": True,
            "run_health_gate": "all 4 executions completed with 0 item/eval/telemetry failures",
            "item_gate": f"{CORRECTNESS_EVALUATOR} >= {APPROVAL_GATE_MIN_CORRECTNESS:.2f}",
            "target_pipeline_id": resolved.pipeline_id,
        },
        "correctness_evaluator": CORRECTNESS_EVALUATOR,
        "datasets": list(DATASETS),
        "total_expected_items": sum(d["expected_items"] for d in DATASETS),
    }

    if not args.start:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        print("Prepared only. Pass --start to warm models and run the experiment.")
        return 0

    from app.storage import initialize

    initialize()
    warmup_info = _warmup(resolved)
    print(f"WARMUP DONE {json.dumps(warmup_info, ensure_ascii=False)}", flush=True)
    results = _run_datasets()
    cache_refresh = _refresh_gated_cache(resolved, results)

    summary = {
        **plan,
        "status": "completed" if cache_refresh.get("refreshed") else "completed_with_gate_warnings",
        "warmup": warmup_info,
        "executions": [
            {
                "dataset_name": spec["dataset_name"],
                "dataset_version": result.get("dataset_version"),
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
            }
            for spec, result in zip(DATASETS, results)
        ],
        "post_run_cache_refresh_result": cache_refresh,
    }
    args.output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if cache_refresh.get("refreshed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
