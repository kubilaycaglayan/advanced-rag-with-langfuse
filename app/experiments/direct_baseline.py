"""Run a question-only, no-retrieval baseline on configured Langfuse datasets."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
import uuid
from functools import partial
from pathlib import Path
from typing import Any

from app.corpus_config import corpus_data_dir
from app.evaluation.judges import correctness
from app.evaluation.specs import CORRECTNESS_SPECS, DEFAULT_CORRECTNESS
from app.experiments.datasets import _dataset_for, _item_question
from app.experiments.metadata import _jsonable
from app.experiments.telemetry import _client, _flush_client, _verify_trace_upload
from app.identity import dataset_snapshot, source_manifest
from app.models.agent import _agent_chat
from app.observability import observation, trace_scope, update, use_client
from app.pipelines.catalog import load_catalog
from app.pipelines.resolver import resolve
from app.prompt_assets import ManagedJudgePrompt, load_managed_evaluators
from app.ttft import (experiment_throughput_evaluator, experiment_throughput_run_evaluator,
                      experiment_ttft_evaluator, experiment_ttft_run_evaluator,
                      finalize_experiment_result, measure_generation, summarize_throughput,
                      summarize_ttft, ttft_request)


DEFAULT_PLAN = Path(__file__).resolve().parents[2] / "docs/experiments/direct-model-baseline.json"


def prompt_messages(question: str, *, titles: list[str], author: str) -> list[dict[str, str]]:
    if not question.strip() or not titles or not author.strip():
        raise ValueError("question, book titles, and author are required")
    books = "\n".join(f"- {title}" for title in titles)
    return [
        {"role": "system", "content": "Answer the user's question directly about the named books. "
         "Use your own knowledge. If you do not know, say so. Do not invent citations."},
        {"role": "user", "content": f"Books by {author}:\n{books}\n\nQuestion: {question}"},
    ]


def _usage(reply: dict[str, Any], provider: str, model: str) -> dict[str, Any]:
    usage = reply.get("provider_usage") or {}
    incoming = int(usage.get("prompt_tokens", reply.get("prompt_eval_count", 0)) or 0)
    outgoing = int(usage.get("completion_tokens", reply.get("eval_count", 0)) or 0)
    result = {"provider": provider, "model": model, "input_tokens": incoming,
              "output_tokens": outgoing, "total_tokens": int(usage.get("total_tokens") or incoming + outgoing),
              "cached_input_tokens": int(usage.get("cached_prompt_tokens") or 0),
              "reasoning_tokens": int(usage.get("reasoning_tokens") or 0)}
    eval_duration_ns = int(reply.get("eval_duration") or 0)
    if outgoing > 0 and eval_duration_ns > 0:
        result["eval_ms"] = round(eval_duration_ns / 1_000_000, 1)
        result["decode_tokens_per_second"] = round(outgoing * 1_000_000_000 / eval_duration_ns, 4)
    return result


def _answer(question: str, *, titles: list[str], author: str, settings: Any, client: Any) -> dict[str, Any]:
    messages = prompt_messages(question, titles=titles, author=author)
    started = time.perf_counter()
    initial_metadata = {"provider": settings.provider, "reasoning_effort": settings.reasoning_effort,
                        "retrieval": False, "tool_count": 0}
    with use_client(client), observation("direct model answer", as_type="generation", model=settings.model,
            input=messages, metadata=initial_metadata) as generation, \
            measure_generation(generation, "direct model answer", metadata=initial_metadata) as generation_measurement:
        try:
            chat_kwargs: dict[str, Any] = {}
            if generation_measurement is not None:
                chat_kwargs["on_content"] = generation_measurement.on_content
                chat_kwargs["on_output_delta"] = generation_measurement.on_output_delta
                chat_kwargs["stream_for_measurement"] = generation_measurement.request.measurement_streaming
            reply = _agent_chat(messages, None, settings, compact=False, **chat_kwargs)
            if generation_measurement is not None:
                generation_measurement.finish(reply)
            answer = str((reply.get("message") or {}).get("content") or "").strip()
            if not answer:
                raise ValueError("model returned an empty answer")
            usage = _usage(reply, settings.provider, settings.model)
            if generation_measurement is not None and "decode_tokens_per_second" not in usage:
                if generation_measurement.decode_tokens_per_second is not None:
                    usage["decode_tokens_per_second"] = generation_measurement.decode_tokens_per_second
            latency = round(time.perf_counter() - started, 4)
            metadata = {"latency_seconds": latency, **usage}
            if generation_measurement is not None:
                metadata = generation_measurement.metadata(metadata)
            update(generation, output=answer,
                   usage_details={"input": usage["input_tokens"], "output": usage["output_tokens"],
                                  "total": usage["total_tokens"], "input_cached_tokens": usage["cached_input_tokens"]},
                   metadata=metadata)
            return {"answer": answer, "latency_seconds": latency, "usage": usage}
        except Exception as exc:
            latency = round(time.perf_counter() - started, 4)
            if generation_measurement is not None:
                generation_measurement.fail(exc)
                generation_measurement.close()
            metadata = {"latency_seconds": latency}
            if generation_measurement is not None:
                metadata = generation_measurement.metadata(metadata)
            update(generation, level="ERROR", status_message=f"{type(exc).__name__}: {exc}",
                   metadata=metadata)
            return {"answer": "", "error": f"{type(exc).__name__}: {exc}", "latency_seconds": latency}


def _verify_observations(client: Any, trace_id: str, evaluator_name: str) -> str | None:
    required = {"direct model answer", evaluator_name}
    for attempt in range(5):
        names: set[str] = set()
        try:
            cursor = None
            seen_cursors: set[str] = set()
            while True:
                page = client.api.observations.get_many(trace_id=trace_id, limit=100, cursor=cursor)
                names.update(item.name for item in page.data or [])
                cursor = page.meta.cursor if page.meta else None
                if not cursor or cursor in seen_cursors:
                    break
                seen_cursors.add(cursor)
            if required <= names:
                return None
        except Exception as exc:
            if attempt == 4:
                return f"observation lookup failed: {type(exc).__name__}: {exc}"
        if attempt < 4:
            time.sleep(0.5)
    return f"missing observations: {sorted(required - names)}"


def run(plan_path: Path, output_dir: Path | None = None) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    datasets = plan["datasets"]
    titles = plan["books"]["titles"]
    author = plan["books"]["author"]
    if len(datasets) != 4 or len(set(datasets)) != 4:
        raise ValueError("the direct baseline plan must name four distinct datasets")
    prompt_messages("Validation question?", titles=titles, author=author)
    catalog = load_catalog()
    pipeline = plan.get("pipeline") or catalog.default
    resolved = resolve(pipeline)
    settings = resolved.agent_settings
    evaluator_name = plan.get("correctness_evaluator", DEFAULT_CORRECTNESS)
    if evaluator_name not in CORRECTNESS_SPECS:
        raise ValueError(f"unknown correctness evaluator: {evaluator_name}")
    managed = load_managed_evaluators()
    evaluator = managed[evaluator_name]
    evaluator_id = hashlib.sha256(json.dumps({"name": evaluator_name, "asset": evaluator},
                                           sort_keys=True, default=str).encode()).hexdigest()
    execution_id = str(uuid.uuid4())
    destination = output_dir or corpus_data_dir() / "direct-baseline" / execution_id
    destination.mkdir(parents=True, exist_ok=False)
    source = source_manifest(str(Path(__file__).resolve().parents[2]))
    manifest = {"execution_id": execution_id, "mode": "direct-model-no-rag", "datasets": datasets,
                "books": plan["books"], "prompt_template": prompt_messages("{question}", titles=titles, author=author),
                "pipeline_version_for_model_selection": resolved.version, "model_settings": settings.__dict__,
                "correctness_evaluator": evaluator_name, "managed_evaluator": evaluator,
                "evaluator_id": evaluator_id, "source_manifest": source}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    client = _client()
    summary: dict[str, Any] = {"execution_id": execution_id, "manifest": str(destination / "manifest.json"), "datasets": {}}
    try:
        for dataset_name in datasets:
            dataset, version = _dataset_for({"dataset_name": dataset_name}, client)
            items = list(dataset.items)
            if not items:
                raise ValueError(f"dataset {dataset_name!r} is empty")
            snapshot = dataset_snapshot([{"id": item.id, "input": item.input,
                                          "expected_output": item.expected_output, "metadata": item.metadata}
                                         for item in items], dataset_id=dataset.id, dataset_name=dataset.name, version=version)
            run_name = f"direct-{execution_id}-{dataset_name.replace(' ', '-')}"

            def _task(*, item: Any, **_kwargs: Any) -> dict[str, Any]:
                question = str(_item_question(item) or "")
                with trace_scope(metadata={"execution_id": execution_id, "dataset_item_id": item.id,
                                           "dataset_version": version.isoformat(), "experiment_run": run_name,
                                           "baseline_mode": "direct-model-no-rag", "agent_model": settings.model},
                                 tags=["direct-model", f"pipeline-model:{resolved.version}"]):
                    return _answer(question, titles=titles, author=author, settings=settings, client=client)

            def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
                with ttft_request(clock_start="experiment_task", measurement_streaming=True) as timing:
                    try:
                        result = _task(item=item, **kwargs)
                    except Exception as exc:
                        result = {"error": f"{type(exc).__name__}: {exc}", "answer": "", "citations": []}
                        finalize_experiment_result(result, timing, client)
                        raise
                    return finalize_experiment_result(result, timing, client)

            sdk_flush = client.flush
            client.flush = lambda: None  # type: ignore[method-assign]
            try:
                result = client.run_experiment(
                    name=f"{dataset.name} direct model baseline", run_name=run_name,
                    description=f"No retrieval or tools; model settings selected from {resolved.version}",
                    data=items, task=task,
                    evaluators=[partial(correctness, evaluator_id=evaluator_id, langfuse_client=client,
                        spec=CORRECTNESS_SPECS[evaluator_name], managed_prompt=ManagedJudgePrompt(evaluator),
                        evaluator_version=evaluator["version"], managed_evaluator_id=evaluator["id"]),
                        experiment_ttft_evaluator,
                        experiment_throughput_evaluator],
                    run_evaluators=[experiment_ttft_run_evaluator, experiment_throughput_run_evaluator],
                    max_concurrency=1, metadata={"execution_id": execution_id, "baseline_mode": "direct-model-no-rag",
                                                 "pipeline_version_for_model_selection": resolved.version,
                                                 "model": settings.model, "provider": settings.provider,
                                                 "evaluator_id": evaluator_id, "dataset_version": version.isoformat()},
                    _dataset_version=version)
            finally:
                client.flush = sdk_flush  # type: ignore[method-assign]
            rows = [{"item_id": row.item.id, "question": _item_question(row.item), "trace_id": row.trace_id,
                     "output": _jsonable(row.output), "evaluations": [_jsonable(score) for score in row.evaluations]}
                    for row in result.item_results]
            values = [float(score["value"]) for row in rows for score in row["evaluations"]
                      if score.get("name") == evaluator_name and isinstance(score.get("value"), (int, float))]
            dataset_result = {"dataset_id": dataset.id, "dataset_version": version.isoformat(),
                              "snapshot_sha256": snapshot["sha256"], "item_count": len(items),
                              "dataset_run_id": result.dataset_run_id, "dataset_run_url": result.dataset_run_url,
                              "mean_correctness": sum(values) / len(values) if values else None,
                              "ttft": summarize_ttft(rows),
                              "throughput": summarize_throughput(rows),
                              "scored_count": len(values),
                              "failed_answer_count": sum(bool(row["output"].get("error")) for row in rows),
                              "evaluation_failure_count": sum(score.get("name") == f"{evaluator_name}_error"
                                                              for row in rows for score in row["evaluations"]),
                              "items": rows}
            path = destination / f"{dataset_name.replace(' ', '-')}.json"
            path.write_text(json.dumps(dataset_result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
            summary["datasets"][dataset_name] = {"results": str(path), "run_url": result.dataset_run_url,
                                                 "mean_correctness": dataset_result["mean_correctness"],
                                                 "ttft": dataset_result["ttft"],
                                                 "throughput": dataset_result["throughput"],
                                                 "item_count": len(items), "scored_count": len(values),
                                                 "failed_answer_count": dataset_result["failed_answer_count"],
                                                 "evaluation_failure_count": dataset_result["evaluation_failure_count"]}
        cleanup = _flush_client(client)
        if cleanup.get("error"):
            raise RuntimeError(cleanup["error"])
        for dataset_name, details in summary["datasets"].items():
            rows = json.loads(Path(details["results"]).read_text(encoding="utf-8"))["items"]
            failures = []
            for row in rows:
                failure = _verify_trace_upload(client, row["trace_id"])
                if failure is None and not row["output"].get("error") and any(
                        score.get("name") == evaluator_name for score in row["evaluations"]):
                    failure = _verify_observations(client, row["trace_id"], evaluator_name)
                failures.append(failure)
            failures = [failure for failure in failures if failure]
            if failures:
                raise RuntimeError(f"{dataset_name}: trace upload verification failed: {failures[:3]}")
        summary["status"] = ("completed" if all(
            details["scored_count"] == details["item_count"] and not details["failed_answer_count"]
            and not details["evaluation_failure_count"] and details["run_url"]
            for details in summary["datasets"].values()) else "partial")
        (destination / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        return summary
    finally:
        if not (destination / "summary.json").exists():
            _flush_client(client)


def cli() -> None:
    parser = argparse.ArgumentParser(description="Run a traced direct-model baseline on four Langfuse datasets")
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.plan, args.output_dir), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    cli()
