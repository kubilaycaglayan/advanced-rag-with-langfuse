"""Question-scoped, in-memory index access telemetry.

Events are deliberately kept out of Langfuse's synchronous observation API. The
answering path only appends compact dictionaries; experiment execution attaches
outcomes and persists them with its existing result artifact.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import hashlib
import itertools
import json
import time
from typing import Any, Callable, Iterator


@dataclass
class AccessContext:
    question_id: str | None = None
    run_id: str | None = None
    trace_id: str | None = None
    parent_observation_id: str | None = None
    started: float = field(default_factory=time.perf_counter)
    stage: str = "unknown"
    model_turn: int | None = None
    tool_name: str | None = None
    tool_ordinal: int | None = None
    tool_observation_id: str | None = None
    sequence: itertools.count = field(default_factory=lambda: itertools.count(1))
    events: list[dict[str, Any]] = field(default_factory=list)
    requests: list[dict[str, Any]] = field(default_factory=list)
    completeness_errors: list[str] = field(default_factory=list)
    metrics_collection_ms: float = 0.0
    seen_passages: set[str] = field(default_factory=set)
    parent_access_id: str | None = None


_active: ContextVar[AccessContext | None] = ContextVar("index_access_context", default=None)


@contextmanager
def question_scope(*, question_id: str | None = None, run_id: str | None = None,
                   trace_id: str | None = None) -> Iterator[AccessContext]:
    context = AccessContext(question_id=question_id, run_id=run_id, trace_id=trace_id)
    token = _active.set(context)
    try:
        yield context
    finally:
        _active.reset(token)


def current() -> AccessContext | None:
    return _active.get()


def find_access_id(*, access_method: str | None = None,
                   returned_index_id: str | None = None,
                   returned_passage_id: str | None = None) -> str | None:
    """Find the latest logical access that returned a specified index or passage ID."""
    context = current()
    if context is None:
        return None
    for event in reversed(context.events):
        if access_method is not None and event.get("access_method") != access_method:
            continue
        if returned_index_id is not None and returned_index_id not in event.get("returned_index_ids", []):
            continue
        if returned_passage_id is not None and returned_passage_id not in event.get("returned_passage_ids", []):
            continue
        return event.get("access_id")
    return None


@contextmanager
def access_parent(access_id: str | None) -> Iterator[None]:
    """Attach a nested index operation to an already completed logical access."""
    context = current()
    if context is None or access_id is None:
        yield
        return
    previous = context.parent_access_id
    context.parent_access_id = access_id
    try:
        yield
    finally:
        context.parent_access_id = previous


@contextmanager
def attribution(*, stage: str | None = None, model_turn: int | None = None,
                tool_name: str | None = None, tool_ordinal: int | None = None,
                tool_observation_id: str | None = None) -> Iterator[None]:
    context = current()
    if context is None:
        yield
        return
    previous = (context.stage, context.model_turn, context.tool_name,
                context.tool_ordinal, context.tool_observation_id)
    if stage is not None:
        context.stage = stage
    if model_turn is not None:
        context.model_turn = model_turn
    if tool_name is not None:
        context.tool_name = tool_name
    if tool_ordinal is not None:
        context.tool_ordinal = tool_ordinal
    if tool_observation_id is not None:
        context.tool_observation_id = tool_observation_id
    try:
        yield
    finally:
        (context.stage, context.model_turn, context.tool_name,
         context.tool_ordinal, context.tool_observation_id) = previous


def record_access(*, index_id: str, access_method: str, access_kind: str,
                  returned_passage_ids: list[str] | None = None,
                  returned_index_ids: list[str] | None = None,
                  provenance: dict[str, list[str]] | None = None,
                  cache_status: str = "not_applicable", status: str = "success",
                  error: str | None = None, started: float | None = None,
                  ended: float | None = None, parent_access_id: str | None = None,
                  result_order: list[str] | None = None,
                  source_cache_status: str | None = None,
                  access_id: str | None = None) -> dict[str, Any] | None:
    context = current()
    if context is None:
        return None
    end = time.perf_counter() if ended is None else ended
    start = end if started is None else started
    number = access_id or f"{next(context.sequence):06d}"
    passage_ids = list(returned_passage_ids or [])
    first_seen = {pid: pid not in context.seen_passages for pid in passage_ids}
    context.seen_passages.update(passage_ids)
    event = {
        "question_id": context.question_id, "run_id": context.run_id,
        "trace_id": context.trace_id, "access_id": number,
        "parent_access_id": parent_access_id or context.parent_access_id,
        "index_id": index_id, "access_method": access_method,
        "stage": context.stage, "model_turn": context.model_turn,
        "tool_name": context.tool_name, "tool_ordinal": context.tool_ordinal,
        "tool_observation_id": context.tool_observation_id,
        "request_start_offset_s": max(0.0, start - context.started),
        "response_end_offset_s": max(0.0, end - context.started),
        "inner_latency_ms": max(0.0, (end - start) * 1000.0),
        "access_kind": access_kind, "cache_status": cache_status,
        "source_cache_status": source_cache_status,
        "status": status, "error": error,
        "returned_passage_ids": passage_ids,
        "returned_index_ids": list(returned_index_ids or []),
        "result_order": list(result_order if result_order is not None else passage_ids),
        "provenance": provenance or {},
        "first_seen_by_question": first_seen,
        "final_citation_overlap": [], "correctness_score": None,
        "usefulness_classification": None,
    }
    context.events.append(event)
    return event


def run_access(*, index_id: str, access_method: str, access_kind: str,
               operation: Callable[[], Any], passage_ids: Callable[[Any], list[str]] | None = None,
               index_ids: Callable[[Any], list[str]] | None = None,
               provenance: Callable[[Any], dict[str, list[str]]] | None = None,
               cache_status: str | Callable[[], str] = "not_applicable",
               source_cache_status: str | Callable[[], str] | None = None,
               result_status: Callable[[Any], str] | None = None) -> Any:
    """Time and record one logical operation without changing its return value."""
    started = time.perf_counter()
    context = current()
    reserved_id = f"{next(context.sequence):06d}" if context is not None else None
    previous_parent = context.parent_access_id if context is not None else None
    if context is not None:
        context.parent_access_id = reserved_id
    try:
        result = operation()
    except Exception as exc:
        ended = time.perf_counter()
        recorder_started = time.perf_counter() if context is not None else None
        try:
            event = record_access(index_id=index_id, access_method=access_method,
                          access_kind=access_kind, cache_status=(cache_status() if callable(cache_status) else cache_status),
                          status="error", error=f"{type(exc).__name__}: {exc}",
                          started=started, ended=ended, access_id=reserved_id,
                          parent_access_id=previous_parent)
            if event is not None:
                event["parent_access_id"] = previous_parent
        except Exception as recorder_error:
            if context is not None:
                context.completeness_errors.append(f"Access recorder failed: {type(recorder_error).__name__}")
        if context is not None:
            context.parent_access_id = previous_parent
            context.metrics_collection_ms += (time.perf_counter() - recorder_started) * 1000.0
        raise
    ended = time.perf_counter()
    recorder_started = time.perf_counter() if context is not None else None
    try:
        passages = passage_ids(result) if passage_ids else []
        indexes = index_ids(result) if index_ids else []
        mapping = provenance(result) if provenance else {}
        status = result_status(result) if result_status else ("empty" if not passages and not indexes else "success")
        event = record_access(index_id=index_id, access_method=access_method,
                      access_kind=access_kind, returned_passage_ids=passages,
                      returned_index_ids=indexes, provenance=mapping,
                      cache_status=(cache_status() if callable(cache_status) else cache_status), status=status,
                      started=started, ended=ended, access_id=reserved_id,
                      parent_access_id=previous_parent,
                      source_cache_status=(source_cache_status() if callable(source_cache_status) else source_cache_status))
        if event is not None:
            event["parent_access_id"] = previous_parent
    except Exception:
        # Instrumentation must never alter retrieval behavior.
        if context is not None:
            context.completeness_errors.append("Access result could not be recorded")
    if context is not None:
        context.parent_access_id = previous_parent
        context.metrics_collection_ms += (time.perf_counter() - recorder_started) * 1000.0
    return result


def snapshot() -> dict[str, Any]:
    context = current()
    if context is None:
        return {"index_access_events": [], "qdrant_requests": []}
    return {"index_access_events": context.events, "qdrant_requests": context.requests,
            "metrics_completeness_errors": context.completeness_errors,
            "metrics_collection_ms": round(context.metrics_collection_ms, 3),
            "index_metrics_parent_observation_id": context.parent_observation_id}


def compact_access_batch(batch: dict[str, Any]) -> dict[str, Any]:
    """Deduplicate repeated provenance maps for Langfuse transport.

    Local experiment results keep every full per-event field. Langfuse batches
    store repeated ID lists, first-seen flags, citation overlaps, and provenance
    once in a shared table and point to it from events, retaining exact joins.
    """
    event_data_table: dict[str, dict[str, Any]] = {}
    compact_events = []
    for source_event in batch.get("index_access_events", []):
        event = dict(source_event)
        returned_passages = event.get("returned_passage_ids", [])
        first_seen = event.get("first_seen_by_question", {})
        event_data = {
            "returned_passage_ids": event.pop("returned_passage_ids", []),
            "returned_index_ids": event.pop("returned_index_ids", []),
            "provenance": event.pop("provenance", {}),
            "first_seen_passage_ids": [pid for pid, seen in first_seen.items() if seen],
            "final_citation_overlap": event.pop("final_citation_overlap", []),
        }
        event.pop("first_seen_by_question", None)
        result_order = event.pop("result_order", returned_passages)
        if result_order != returned_passages:
            event_data["result_order"] = result_order
        else:
            event["result_order_matches_passage_ids"] = True
        encoded = json.dumps(event_data, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"))
        reference = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        event_data_table.setdefault(reference, event_data)
        event["event_data_ref"] = reference
        compact_events.append(event)
    compact = dict(batch)
    compact.pop("index_metrics_parent_observation_id", None)
    compact["index_access_events"] = compact_events
    compact["event_data_table"] = event_data_table
    compact["event_data_format"] = "deduplicated-index-access-v1"
    return compact


def expand_compact_access_batch(batch: dict[str, Any]) -> dict[str, Any]:
    """Rebuild original event fields from the Langfuse transport representation."""
    expanded_events = []
    table = batch.get("event_data_table", {})
    for compact_event in batch.get("index_access_events", []):
        event = dict(compact_event)
        event_data = table[event.pop("event_data_ref")]
        matches_returned = event.pop("result_order_matches_passage_ids", False)
        event.update({key: value for key, value in event_data.items()
                      if key not in {"first_seen_passage_ids"}})
        if matches_returned:
            event["result_order"] = list(event_data["returned_passage_ids"])
        first_seen_ids = set(event_data["first_seen_passage_ids"])
        event["first_seen_by_question"] = {
            passage_id: passage_id in first_seen_ids
            for passage_id in event_data["returned_passage_ids"]
        }
        expanded_events.append(event)
    expanded = dict(batch)
    for key in ("event_data_table", "event_data_format"):
        expanded.pop(key, None)
    expanded["index_access_events"] = expanded_events
    return expanded


def record_qdrant(method: str, collection: str, started: float, result: Any = None,
                  error: BaseException | None = None) -> None:
    """Record an actual Qdrant API call; called only after the call returns."""
    context = current()
    if context is None:
        return
    recorder_started = time.perf_counter()
    ended = time.perf_counter()
    points = result[0] if method == "scroll" and isinstance(result, tuple) else getattr(result, "points", None)
    if method == "retrieve":
        points = result
    ids = [str(point.id) for point in (points or []) if getattr(point, "id", None) is not None]
    continuation = result[1] if method == "scroll" and isinstance(result, tuple) else None
    context.requests.append({
        "question_id": context.question_id, "run_id": context.run_id,
        "trace_id": context.trace_id,
        "request_id": f"qdrant-{len(context.requests) + 1:06d}",
        "parent_access_id": context.parent_access_id,
        "collection": collection, "request_method": method,
        "request_start_offset_s": max(0.0, started - context.started),
        "response_end_offset_s": max(0.0, ended - context.started),
        "duration_ms": max(0.0, (ended - started) * 1000.0),
        "page_number": sum(1 for row in context.requests if row["request_method"] == method
                            and row["collection"] == collection
                            and row.get("parent_access_id") == context.parent_access_id) + 1 if method == "scroll" else None,
        "continuation_marker": str(continuation)[:256] if continuation is not None else None,
        "result_count": len(ids), "result_ids": ids,
        "status": "error" if error else ("empty" if not ids else "success"),
        "error": f"{type(error).__name__}: {error}" if error else None,
    })
    context.metrics_collection_ms += (time.perf_counter() - recorder_started) * 1000.0


def qdrant_call(method: str, collection: str, operation: Callable[[], Any]) -> Any:
    """Run one physical Qdrant API call and record it when a question is active."""
    started = time.perf_counter()
    try:
        result = operation()
    except Exception as exc:
        try:
            record_qdrant(method, collection, started, error=exc)
        except Exception as recorder_error:
            context = current()
            if context is not None:
                context.completeness_errors.append(f"Qdrant {method} recorder failed: {type(recorder_error).__name__}")
        raise
    try:
        record_qdrant(method, collection, started, result=result)
    except Exception as exc:
        context = current()
        if context is not None:
            context.completeness_errors.append(f"Qdrant {method} recorder failed: {type(exc).__name__}")
    return result
