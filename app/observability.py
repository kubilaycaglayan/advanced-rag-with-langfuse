"""Fail-open Langfuse observation contexts for interactive and judge calls."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import logging
import os
import sys
from typing import Any, Callable, Iterator

logger = logging.getLogger(__name__)
_client_context: ContextVar[Any | None] = ContextVar("corpus_langfuse_client", default=None)


def pack_scope_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    """Keep useful Alienist trace identity fields within OTel attribute limits.

    Langfuse propagates each metadata entry as a separate OpenTelemetry
    attribute. The full Alienist run metadata belongs on the experiment and
    execution manifest; nested spans only need the compact join keys and model
    selection. Millennium keeps its existing metadata shape unchanged.
    """
    if os.getenv("CORPUS_ID", "millennium") != "thealienist":
        return attributes
    packed = dict(attributes)
    metadata = packed.get("metadata")
    if isinstance(metadata, dict):
        trace_keys = {
            "execution_id", "dataset_id", "dataset_version", "dataset_item_id",
            "pipeline_id", "pipeline_version", "pipeline_derived", "evaluator_id",
            "experiment_run", "answer_cache_status", "answer_cache_match_type", "agent_provider", "agent_model",
            "agent_reasoning_effort", "agent_think", "agent_context_length",
            "agent_compact_tool_schemas", "agent_system_prompt_mode", "execution_backend",
            # Compact TTFT metadata stays safe within OTel attribute limits.
            "ttft_json",
            "answer_ttft_seconds", "agent_ttft_seconds", "shortcut_ttft_seconds",
            "ttft_status", "ttft_source", "ttft_delivery", "ttft_generation_id",
            "ttft_clock_start", "ttft_measurement_version",
        }
        packed["metadata"] = {key: value for key, value in metadata.items() if key in trace_keys}
    return packed


@contextmanager
def use_client(client: Any) -> Iterator[None]:
    token = _client_context.set(client)
    try:
        yield
    finally:
        _client_context.reset(token)


@contextmanager
def _safe_context(context: Any, *, on_error: Callable[[Exception], None] | None = None) -> Iterator[Any | None]:
    """Enter/exit telemetry separately from application work; never suppress work errors."""
    try:
        handle = context.__enter__()
    except Exception as exc:
        logger.debug("Langfuse context entry failed", exc_info=True)
        _report_error(on_error, exc)
        yield None
        return
    try:
        yield handle
    except BaseException:
        exception = sys.exc_info()
        try:
            context.__exit__(*exception)
        except Exception as exc:
            logger.debug("Langfuse context cleanup failed", exc_info=True)
            _report_error(on_error, exc)
        raise
    else:
        try:
            context.__exit__(None, None, None)
        except Exception as exc:
            logger.debug("Langfuse context exit failed", exc_info=True)
            _report_error(on_error, exc)


@contextmanager
def trace_scope(**attributes: Any) -> Iterator[None]:
    """Attach trace attributes without letting telemetry skip or suppress work."""
    context = nullcontext(None)
    try:
        from app.corpus_profiles import langfuse_enabled
        if langfuse_enabled():
            from langfuse import propagate_attributes
            context = propagate_attributes(**pack_scope_attributes(attributes))
    except Exception:
        logger.debug("Langfuse trace scope setup failed", exc_info=True)
    with _safe_context(context):
        yield


@contextmanager
def observation(name: str, *, as_type: str = "span", input: Any = None,
                model: str | None = None, prompt: Any = None, metadata: dict[str, Any] | None = None,
                on_error: Callable[[Exception], None] | None = None) -> Iterator[Any | None]:
    context = nullcontext(None)
    try:
        from app.corpus_profiles import langfuse_enabled
        if langfuse_enabled():
            client = _client_context.get()
            if client is None:
                from langfuse import get_client
                client = get_client()
            context = client.start_as_current_observation(as_type=as_type, name=name,
                                                          input=input, model=model, metadata=metadata, prompt=prompt)
    except Exception as exc:
        logger.debug("Langfuse observation setup failed", exc_info=True)
        if on_error is not None:
            _report_error(on_error, exc)
    with _safe_context(context, on_error=on_error) as obs:
        try:
            yield obs
        except BaseException as exc:
            update(obs, level="ERROR", status_message=f"{type(exc).__name__}: {exc}")
            raise


def _report_error(callback: Callable[[Exception], None] | None, error: Exception) -> None:
    if callback is None:
        return
    try:
        callback(error)
    except Exception:
        logger.debug("Langfuse error callback failed", exc_info=True)


def update(observation: Any | None, **fields: Any) -> None:
    if observation is None:
        return
    try:
        observation.update(**fields)
    except Exception:
        logger.debug("Langfuse observation update failed", exc_info=True)


def record_cache_lookup(layer: str, status: str, duration_seconds: float,
                        source_trace_id: str | None = None, *, input: Any = None,
                        output: Any = None, compute_seconds: float | None = None,
                        saved_seconds: float | None = None, operation: str | None = None,
                        write_status: str | None = None,
                        extra_metadata: dict[str, Any] | None = None) -> None:
    """Record a cache layer result as a named, searchable Langfuse span."""
    details: dict[str, Any] = {
        "cache_layer": layer,
        "cache_status": status,
        "cache_lookup_seconds": round(max(0.0, duration_seconds), 6),
    }
    if source_trace_id:
        details["cache_source_trace_id"] = source_trace_id
    if compute_seconds is not None:
        details["cache_compute_seconds"] = round(max(0.0, compute_seconds), 6)
    if saved_seconds is not None:
        details["cache_saved_seconds"] = round(max(0.0, float(saved_seconds)), 6)
    if operation is not None:
        details["cache_operation"] = operation
    if write_status is not None:
        details["cache_write_status"] = write_status
    if extra_metadata:
        for key, value in extra_metadata.items():
            if value is not None and key not in details:
                details[key] = value
    with observation(f"cache {status}: {layer}", as_type="span",
                     input=input if input is not None else {"cache_layer": layer},
                     metadata=details) as obs:
        update(obs, output=output if output is not None else details)
