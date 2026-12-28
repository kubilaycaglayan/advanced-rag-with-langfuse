"""experiments / execution responsibilities."""
from __future__ import annotations

from app.answering.cache_identity import answer_cache_identity
from app.cache import answers as answer_cache
from app.cache.intermediate import scope_for as intermediate_cache_scope
from app.cache.intermediate import use_cache as use_intermediate_cache
from app.corpus_config import corpus_config
from app.corpus_config import corpus_data_dir
from app.corpus_config import langfuse_project
from app.evaluation.judges import citation_support
from app.evaluation.judges import correctness
from app.evaluation.judges import is_explicit_abstention
from app.evaluation.specs import CORRECTNESS_SPECS
from app.evaluation.specs import DEFAULT_CORRECTNESS
from app.evaluation.specs import evaluator_manifest
from app.experiments.datasets import _dataset_for
from app.experiments.datasets import _item_question
from app.experiments.datasets import _item_session
from app.experiments.metadata import _fingerprints
from app.experiments.metadata import _jsonable
from app.experiments.metadata import pack_experiment_metadata
from app.experiments.store import get_execution
from app.experiments.store import update_execution
from app.experiments.telemetry import _client
from app.experiments.telemetry import _flush_client
from app.experiments.telemetry import _verify_trace_upload
from app.experiments.index_report import build_index_observability
from app.experiments.index_report import enrich_access_events
from app.index_observability import compact_access_batch
from app.identity import dataset_snapshot
from app.indexing.passages import build_index
from app.observability import observation
from app.observability import pack_scope_attributes
from app.observability import record_cache_lookup
from app.observability import use_client
from app.pipelines.resolver import resolve
from app.answering.execution import execute_question as run_resolved_pipeline
from app.prompt_assets import ManagedJudgePrompt
from app.prompt_assets import load_managed_evaluators
from app.ttft import (experiment_ttft_evaluator, experiment_ttft_run_evaluator,
                      finalize_experiment_result, mark_shortcut, summarize_ttft, ttft_request)
from functools import partial
from langfuse import Langfuse
from app.observability import trace_scope as propagate_attributes
from typing import Any
import json
import re
import threading
import time


_active_lock = threading.Lock()


def _cached_output_with_timing(payload: dict[str, Any], source_trace_id: str | None,
                               lookup_seconds: float) -> dict[str, Any]:
    elapsed = round(lookup_seconds, 4)
    output = dict(payload)
    output.update({"answer_cache_status": "hit", "cache_hit": True,
                   "cache_source_trace_id": source_trace_id,
                   "cache_latency_seconds": elapsed, "latency_seconds": elapsed,
                   "timings": {"answer_cache_lookup_seconds": elapsed}})
    return output


def _finalize_experiment_task(result: dict[str, Any], timing: Any, client: Any) -> dict[str, Any]:
    """Finalize one item without scoring the SDK-owned task span directly."""
    return finalize_experiment_result(result, timing, client)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def execute_execution(execution_id: str) -> dict[str, Any]:
    row = get_execution(execution_id)
    if row is None:
        raise KeyError(execution_id)
    payload = json.loads(row["payload_json"])
    execution_dir = corpus_data_dir() / "executions" / execution_id
    execution_dir.mkdir(parents=True, exist_ok=True)
    (execution_dir / "request.json").write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
    update_execution(execution_id, status="running", started=True)
    client: Langfuse | None = None
    client_cleanup_attempted = False
    try:
        # Experiments always compute answers, but refresh reusable intermediate
        # results and correctness-approved answers by default. Explicit bypass
        # remains available for fully isolated runs.
        cache_mode = payload.get("cache_mode", "refresh")
        if cache_mode not in {"use", "bypass", "refresh"}:
            raise ValueError("cache_mode must be use, bypass, or refresh")
        cache_layers = answer_cache.normalize_layers(payload.get("cache_layers"))
        cache_enabled = cache_mode != "bypass" and "answer" in cache_layers
        resolved = resolve(payload.get("pipeline"), payload.get("settings"))
        config = resolved.config
        client = _client()
        dataset, version = _dataset_for(payload, client)
        correctness_name = payload.get("correctness_evaluator") or DEFAULT_CORRECTNESS
        if correctness_name not in CORRECTNESS_SPECS:
            raise ValueError(f"correctness_evaluator must be one of {sorted(CORRECTNESS_SPECS)}")
        managed_evaluators = load_managed_evaluators()
        all_items = list(dataset.items)
        snapshot = dataset_snapshot([{"id": item.id, "input": item.input, "expected_output": item.expected_output, "metadata": item.metadata} for item in all_items],
                                    dataset_id=dataset.id, dataset_name=dataset.name, version=version)
        requested_ids = payload.get("item_ids")
        if requested_ids:
            missing = sorted(set(requested_ids) - {item.id for item in all_items})
            if missing:
                raise ValueError(f"item_ids are not present in pinned dataset version: {missing}")
            items = [item for item in all_items if item.id in set(requested_ids)]
        else:
            items = all_items
        if not items:
            raise ValueError("dataset snapshot contains no selected items")

        if config.entity_index:
            # Selection is read-only: never build scenes/passages while evaluating a card artifact.
            from app.indexing.passages import validate_index
            validate_index(resolved.index["collection"], config)
            index = {"collection": resolved.index["collection"], "entity_index": config.entity_index,
                     "entity_index_checksum": config.entity_index_checksum, "already_indexed": True}
        else:
            index = build_index(config)
        collection = index["collection"]
        if collection != resolved.index["collection"]:
            raise ValueError(f"{resolved.version}: built collection differs from pinned collection")
        pipeline_manifest, evaluator_manifest, corpus_checksum = _fingerprints(config, managed_evaluators, correctness_name, resolved)
        # Include the selected frozen snapshot and exact corpus content in each execution manifest.
        variant = re.sub(r"[^A-Za-z0-9._-]+", "-", payload.get("variant_label", resolved.version)).strip("-")[:50] or "run"
        run_name = f"{variant}-{execution_id}"
        corpus_title = corpus_config().title
        (corpus_data_dir() / "executions" / execution_id).mkdir(parents=True, exist_ok=True)
        manifest = {"execution_id": execution_id, "variant_label": variant, "dataset_snapshot": snapshot,
                    "pipeline": pipeline_manifest, "evaluator": evaluator_manifest,
                    "prompts": {},
                    "index": index, "config": config.manifest(), "run_name": run_name,
                    "selected_item_ids": [item.id for item in items],
                    "answer_cache": {"mode": cache_mode, "layers": list(cache_layers)},
                    "retry_of_execution_id": payload.get("retry_of_execution_id")}
        manifest_path = execution_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")

        cache_scopes: dict[str, dict[str, Any]] = {}
        cache_statuses: dict[str, str] = {}
        index_metrics_by_item: dict[str, dict[str, Any]] = {}

        def _task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
            question = _item_question(item)
            session = _item_session(dataset.name, item)
            cache_scope = answer_cache_identity(str(question), resolved, collection) if cache_enabled else None
            if cache_scope is not None:
                cache_scopes[item.id] = cache_scope
            cached_output, cache_status, cache_source = None, "bypassed", None
            if cache_scope is not None and cache_mode == "use":
                cache_lookup_started = time.perf_counter()
                cached_output, cache_status, cache_source = answer_cache.lookup(cache_scope)
                cache_lookup_seconds = time.perf_counter() - cache_lookup_started
            elif cache_scope is not None:
                cache_status = "refreshed"
                cache_lookup_seconds = 0.0
            else:
                cache_lookup_seconds = 0.0
            cache_statuses[item.id] = "hit" if cached_output is not None else cache_status
            if cached_output is not None and str(cached_output.get("answer") or "").strip():
                # The cached answer is available now, before trace/cache telemetry.
                mark_shortcut("cache")
            try:
                with use_client(client):
                    trace_metadata = {"execution_id": execution_id, "dataset_id": dataset.id,
                            "dataset_version": version.isoformat(), "dataset_item_id": item.id,
                            "pipeline_id": pipeline_manifest["pipeline_id"],
                            "pipeline_version": resolved.version, "pipeline_derived": resolved.derived,
                            "evaluator_id": evaluator_manifest["evaluator_id"], "experiment_run": run_name,
                            "answer_cache_status": cache_statuses[item.id]}
                    if cache_source:
                        trace_metadata["answer_cache_source_trace_id"] = cache_source
                    if resolved.agent_settings:
                        trace_metadata["agent_provider"] = resolved.agent_settings.provider
                        trace_metadata["agent_model"] = resolved.agent_settings.model
                        trace_metadata["agent_reasoning_effort"] = resolved.agent_settings.reasoning_effort
                        trace_metadata["agent_disable_provider_prompt_cache"] = resolved.agent_settings.disable_provider_prompt_cache
                        trace_metadata["agent_think"] = resolved.agent_settings.think
                        trace_metadata["agent_context_length"] = resolved.agent_settings.context_length
                        trace_metadata["agent_automatic_scene_search"] = resolved.agent_settings.initial_scene_probe
                        trace_metadata["agent_scene_candidate_count"] = resolved.agent_settings.scene_candidate_count
                        compact_schemas = bool(getattr(resolved.agent_settings, "compact_tool_schemas", False))
                        trace_metadata["agent_compact_tool_schemas"] = compact_schemas
                        trace_metadata["agent_system_prompt_mode"] = ("compact" if (compact_schemas and getattr(resolved, "corpus_id", "millennium") == "millennium") else "full")
                    trace_metadata["execution_backend"] = getattr(resolved, "execution_backend", "langgraph")
                    trace_metadata.update({k: v for k, v in resolved.version_fields.items() if k.startswith("entity_")})
                    trace_metadata.update({f"managed_eval_{name}": f"{asset['id']}@{asset['version']}"
                                           for name, asset in managed_evaluators.items()})
                    scope_attributes = pack_scope_attributes({
                        "session_id": session,
                        "metadata": trace_metadata,
                        "tags": [f"pipeline:{resolved.pipeline_id}"],
                    })
                    with propagate_attributes(**scope_attributes):
                        # Langfuse limits propagated metadata values to 200 characters.
                        # Observation metadata has no such propagation limit; a JSON
                        # string also stays a single OpenTelemetry attribute.
                        with observation("experiment configuration", metadata={"extended_json": packed_experiment_metadata}):
                            pass
                        record_cache_lookup("answer", cache_statuses[item.id],
                                            cache_lookup_seconds, cache_source,
                                            input={"question": question}, output=cached_output)
                        if cached_output is not None:
                            cached_answer = _cached_output_with_timing(cached_output, cache_source,
                                                                       cache_lookup_seconds)
                            for field in ("index_access_events", "qdrant_requests", "metrics_completeness_errors",
                                          "metrics_collection_ms", "index_metrics_parent_observation_id"):
                                cached_answer.pop(field, None)
                            return cached_answer
                        layer_scope = intermediate_cache_scope(resolved, collection, langfuse_project())
                        with use_intermediate_cache(cache_mode, cache_layers, layer_scope):
                            output = run_resolved_pipeline(str(question), resolved, collection,
                                                          question_id=str(item.id), run_id=execution_id)
                        index_metrics_by_item[item.id] = {
                            key: output.pop(key) for key in
                            ("index_access_events", "qdrant_requests", "metrics_completeness_errors",
                             "metrics_collection_ms", "index_metrics_parent_observation_id")
                            if key in output
                        }
                        output["answer_cache_status"] = cache_status
                        return output
            except Exception as exc:
                return {"error": f"{type(exc).__name__}: {exc}", "answer": "", "citations": [],
                        "candidates": [], "reranked": [], "evidence": ""}

        def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
            # The SDK has already created its spans and dataset-run item here.
            # Start the application clock at task entry, before cache lookup.
            with ttft_request(clock_start="experiment_task", measurement_streaming=True) as timing:
                try:
                    result = _task(item=item, **kwargs)
                except Exception as exc:
                    result = {"error": f"{type(exc).__name__}: {exc}", "answer": "", "citations": [],
                              "candidates": [], "reranked": [], "evidence": ""}
                    _finalize_experiment_task(result, timing, client)
                    raise
                return _finalize_experiment_task(result, timing, client)

        experiment_metadata = {"execution_id": execution_id, "pipeline_id": pipeline_manifest["pipeline_id"],
                      "pipeline_version": resolved.version, "pipeline_derived": resolved.derived,
                      "evaluator_id": evaluator_manifest["evaluator_id"], "dataset_version": version.isoformat(),
                      "variant_label": variant, "snapshot_sha256": snapshot["sha256"],
                      "correctness_evaluator": correctness_name,
                      "answer_cache_mode": cache_mode, "answer_cache_layers": list(cache_layers)}
        if resolved.agent_settings:
            experiment_metadata["agent_provider"] = resolved.agent_settings.provider
            experiment_metadata["agent_model"] = resolved.agent_settings.model
            experiment_metadata["agent_reasoning_effort"] = resolved.agent_settings.reasoning_effort
            experiment_metadata["agent_disable_provider_prompt_cache"] = resolved.agent_settings.disable_provider_prompt_cache
            experiment_metadata["agent_think"] = resolved.agent_settings.think
            experiment_metadata["agent_context_length"] = resolved.agent_settings.context_length
            experiment_metadata["agent_automatic_scene_search"] = resolved.agent_settings.initial_scene_probe
            experiment_metadata["agent_scene_candidate_count"] = resolved.agent_settings.scene_candidate_count
            compact_schemas = bool(getattr(resolved.agent_settings, "compact_tool_schemas", False))
            experiment_metadata["agent_compact_tool_schemas"] = compact_schemas
            experiment_metadata["agent_system_prompt_mode"] = ("compact" if (compact_schemas and getattr(resolved, "corpus_id", "millennium") == "millennium") else "full")
            experiment_metadata["agent_endpoint"] = ("responses" if resolved.agent_settings.provider == "openai"
                                                      and resolved.agent_settings.reasoning_effort != "none"
                                                      else "chat_completions" if resolved.agent_settings.provider == "openai"
                                                      else "ollama")
        experiment_metadata.update({k: v for k, v in resolved.version_fields.items() if k.startswith("entity_")})
        experiment_metadata["execution_backend"] = getattr(resolved, "execution_backend", "langgraph")
        experiment_metadata.update({f"config_{key}": value if isinstance(value, str) else json.dumps(value, sort_keys=True)
                                    for key, value in config.manifest().items() if key != "prompt_hashes"})
        experiment_metadata.update({f"managed_eval_{name}": f"{asset['id']}@{asset['version']}"
                                    for name, asset in managed_evaluators.items()})
        experiment_metadata, packed_experiment_metadata = pack_experiment_metadata(experiment_metadata)
        # The SDK runner flushes internally before returning. Keep that flush in
        # the app's bounded cleanup phase so a stuck SDK queue cannot strand the
        # durable worker before it writes the local result artifact.
        sdk_flush = client.flush
        client.flush = lambda: None  # type: ignore[method-assign]
        try:
            result = client.run_experiment(name=f"{corpus_title} RAG: {variant}", run_name=run_name,
                description=f"Execution {execution_id}; pipeline {pipeline_manifest['pipeline_id']}; dataset version {version.isoformat()}",
                data=items, task=task,
                evaluators=[partial(correctness, evaluator_id=evaluator_manifest["evaluator_id"], langfuse_client=client,
                                    spec=CORRECTNESS_SPECS[correctness_name],
                                    managed_prompt=ManagedJudgePrompt(managed_evaluators[correctness_name]),
                                    evaluator_version=managed_evaluators[correctness_name]["version"],
                                    managed_evaluator_id=managed_evaluators[correctness_name]["id"]),
                            partial(citation_support, evaluator_id=evaluator_manifest["evaluator_id"], langfuse_client=client,
                                    managed_prompt=ManagedJudgePrompt(managed_evaluators["citation_support_v1"]),
                                    evaluator_version=managed_evaluators["citation_support_v1"]["version"],
                                    managed_evaluator_id=managed_evaluators["citation_support_v1"]["id"]),
                            experiment_ttft_evaluator],
                run_evaluators=[experiment_ttft_run_evaluator],
                max_concurrency=1,
                metadata=experiment_metadata, _dataset_version=version)
        finally:
            client.flush = sdk_flush  # type: ignore[method-assign]
        item_results = []
        errors = 0
        score_values: dict[str, list[float]] = {correctness_name: [], "citation_support_v1": []}
        for item_result in result.item_results:
            out = item_result.output
            parent_observation_id = None
            if isinstance(out, dict):
                out.update(index_metrics_by_item.get(item_result.item.id, {}))
                parent_observation_id = out.pop("index_metrics_parent_observation_id", None)
            failed = not isinstance(out, dict) or bool(out.get("error"))
            errors += int(failed)
            scores = []
            correctness_score = None
            for score in item_result.evaluations:
                score_data = _jsonable(score)
                scores.append(score_data)
                name = _get(score, "name")
                value = _get(score, "value")
                if name == correctness_name and isinstance(value, (float, int)) and not isinstance(value, bool):
                    correctness_score = float(value)
                if name in score_values and isinstance(value, (float, int)) and not isinstance(value, bool):
                    score_values[name].append(float(value))
            cache_write = False
            scope = cache_scopes.get(item_result.item.id)
            if (cache_enabled and scope is not None and isinstance(out, dict)
                    and correctness_score is not None and correctness_score >= 0.90):
                cache_write = answer_cache.store_approved(
                    scope, {key: value for key, value in out.items()
                            if key not in {"index_access_events", "qdrant_requests", "metrics_completeness_errors"}},
                    trace_id=item_result.trace_id, approval_source="correctness",
                    correctness_score=correctness_score)
            if isinstance(out, dict):
                out["answer_cache_status"] = cache_statuses.get(item_result.item.id, "bypassed")
                out["answer_cache_approved"] = cache_write
                enrich_access_events(out.get("index_access_events", []),
                                     item_id=str(item_result.item.id), run_id=execution_id,
                                     trace_id=item_result.trace_id,
                                     passage_ids=out.get("passage_ids") or [],
                                     correctness_score=correctness_score)
                if correctness_score is not None and out.get("index_access_events"):
                    try:
                        compacted = compact_access_batch({
                            "index_access_events": out["index_access_events"]})
                        trace_context = {"trace_id": item_result.trace_id}
                        if parent_observation_id:
                            trace_context["parent_span_id"] = parent_observation_id
                        with client.start_as_current_observation(
                                trace_context=trace_context,
                                name="index access outcome batch", as_type="span",
                                input={"logical_access_count": len(out["index_access_events"]),
                                       "correctness_score": correctness_score}) as outcome_observation:
                            outcome_observation.update(output={
                                "question_id": str(item_result.item.id),
                                "run_id": execution_id,
                                "trace_id": item_result.trace_id,
                                "index_access_events": compacted["index_access_events"],
                                "event_data_table": compacted["event_data_table"],
                            })
                    except Exception as exc:
                        out.setdefault("metrics_completeness_errors", []).append(
                            f"Index outcome telemetry could not be queued: {type(exc).__name__}")
            previous_cache_status = cache_statuses.get(item_result.item.id, "bypassed")
            cache_statuses[item_result.item.id] = (
                "approved" if cache_write and previous_cache_status != "hit" else previous_cache_status
            )
            item_results.append({"item_id": item_result.item.id, "session_id": _item_session(dataset.name, item_result.item),
                                 "trace_id": item_result.trace_id, "output": _jsonable(out), "evaluations": scores,
                                 "failed": failed, "answer_cache_status": cache_statuses[item_result.item.id],
                                 "correctness_score": correctness_score})
        index_observability = build_index_observability(item_results)
        means = {name: (sum(values) / len(values) if values else None) for name, values in score_values.items()}
        summaries = {name: {"mean": means[name], "valid_count": len(values)} for name, values in score_values.items()}
        agent_usage_rows = [row["output"].get("agent_usage") for row in item_results
                            if isinstance(row.get("output"), dict)
                            and isinstance(row["output"].get("agent_usage"), dict)]
        agent_usage = {
            "provider": resolved.agent_settings.provider if resolved.agent_settings else None,
            "model": resolved.agent_settings.model if resolved.agent_settings else None,
            "reasoning_effort": resolved.agent_settings.reasoning_effort if resolved.agent_settings else None,
            "endpoint": ("responses" if resolved.agent_settings and resolved.agent_settings.provider == "openai"
                         and resolved.agent_settings.reasoning_effort != "none"
                         else "chat_completions" if resolved.agent_settings and resolved.agent_settings.provider == "openai"
                         else "ollama" if resolved.agent_settings else None),
            "question_count": len(agent_usage_rows),
            "calls": sum(int(usage.get("calls") or 0) for usage in agent_usage_rows),
            "prompt_tokens": sum(int(usage.get("prompt_tokens") or 0) for usage in agent_usage_rows),
            "completion_tokens": sum(int(usage.get("completion_tokens") or 0) for usage in agent_usage_rows),
            "total_tokens": sum(int(usage.get("total_tokens") or 0) for usage in agent_usage_rows),
            "cached_prompt_tokens": sum(int(usage.get("cached_prompt_tokens") or 0) for usage in agent_usage_rows),
            "reasoning_tokens": sum(int(usage.get("reasoning_tokens") or 0) for usage in agent_usage_rows),
            "estimated_cost_usd": round(sum(float(usage.get("estimated_cost_usd") or 0)
                                             for usage in agent_usage_rows), 10),
        }
        codex_scores = [score for row in item_results for score in row["evaluations"]
                        if score.get("name") == "answer_correctness_codex_v1"
                        and isinstance((score.get("metadata") or {}).get("codex_usage"), dict)]
        codex_usage = {key: sum(score["metadata"]["codex_usage"].get(key, 0) for score in codex_scores)
                       for key in ("input_tokens", "cached_input_tokens", "output_tokens")}
        codex_usage["question_count"] = len(codex_scores)
        codex_usage["estimated_per_100_questions"] = {
            key: round(value * 100 / len(codex_scores)) if codex_scores else None
            for key, value in codex_usage.items() if key != "question_count"}
        telemetry_failures = []
        if not result.dataset_run_id:
            telemetry_failures.append("Langfuse did not return a dataset run ID")
        if not result.dataset_run_url:
            telemetry_failures.append("Langfuse did not return a dataset run URL")
        cleanup = _flush_client(client)
        client_cleanup_attempted = True
        if cleanup.get("error"):
            telemetry_failures.append(cleanup["error"])
        for item_result in item_results:
            result_output = item_result.get("output") or {}
            trace_error = _verify_trace_upload(client, item_result["trace_id"],
                                               require_index_batch="index_access_events" in result_output,
                                               require_index_outcomes=(item_result.get("correctness_score") is not None
                                                                       and bool(result_output.get("index_access_events"))))
            if trace_error:
                telemetry_failures.append(f"item {item_result['item_id']}: {trace_error}")
            metric_errors = ((item_result.get("output") or {}).get("metrics_completeness_errors") or [])
            for metric_error in metric_errors:
                telemetry_failures.append(f"item {item_result['item_id']}: {metric_error}")
        payload_result = {"execution_id": execution_id, "status": "partial" if errors or len(item_results) != len(items) else "completed",
                          "retry_of_execution_id": payload.get("retry_of_execution_id"),
                          "dataset_id": dataset.id, "dataset_version": version.isoformat(), "dataset_snapshot_sha256": snapshot["sha256"],
                          "dataset_item_count": len(items), "completed_item_count": len(item_results), "failed_item_count": errors,
                          "index_observability": index_observability,
                          "evaluation_failure_count": sum(1 for row in item_results for score in row["evaluations"] if str(score.get("name", "")).endswith("_error")),
                          "missing_correctness_score_count": sum(1 for row in item_results
                              if not row.get("failed") and row.get("correctness_score") is None),
                          "scores": summaries, "codex_usage": codex_usage, "agent_usage": agent_usage,
                          "ttft": summarize_ttft(item_results),
                          "abstention_count": sum(1 for row in item_results
                              if isinstance(row["output"], dict) and is_explicit_abstention(str(row["output"].get("answer", "")))),
                          "telemetry_failure_count": len(telemetry_failures), "telemetry_errors": telemetry_failures,
                          "pipeline_id": pipeline_manifest["pipeline_id"], "pipeline_version": resolved.version,
                          "pipeline_derived": resolved.derived, "evaluator_id": evaluator_manifest["evaluator_id"],
                          "managed_evaluators": managed_evaluators, "prompts": {},
                          "experiment_id": result.experiment_id, "dataset_run_id": result.dataset_run_id,
                          "dataset_run_url": result.dataset_run_url, "item_results": item_results}
        artifact_path = execution_dir / "results.json"
        artifact_path.write_text(json.dumps(payload_result, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
        if (payload_result["evaluation_failure_count"] or payload_result["missing_correctness_score_count"]
                or payload_result["telemetry_failure_count"]) and payload_result["status"] == "completed":
            payload_result["status"] = "partial"
            artifact_path.write_text(json.dumps(payload_result, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
        update_execution(execution_id, status=payload_result["status"], result=payload_result, finished=True)
        return payload_result
    except Exception as exc:
        if client is not None and not client_cleanup_attempted:
            _flush_client(client)
            client_cleanup_attempted = True
        failure = {"execution_id": execution_id, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        if "resolved" in locals():
            failure.update(resolved.version_fields)
        (execution_dir / "results.json").write_text(json.dumps(failure, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
        update_execution(execution_id, status="failed", result=failure, error=failure["error"], finished=True)
        return failure
    finally:
        if client is not None and not client_cleanup_attempted:
            _flush_client(client)
