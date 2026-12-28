"""Read-only TTFT reports backed by Langfuse's v2 Metrics API.

``timeToFirstToken`` is returned in milliseconds by the Metrics API. Custom
``answer_ttft_seconds`` and ``shortcut_ttft_seconds`` scores remain in seconds.
The helpers deliberately return the API rows instead of inventing cross-trace
percentiles from already aggregated values.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any

from app.ttft import summarize_throughput, summarize_ttft


DEFAULT_WINDOW = timedelta(days=30)


def _iso(value: datetime | str | None, *, default: datetime | None = None) -> str:
    value = value or default
    if value is None:
        raise ValueError("a timestamp is required")
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _range(from_timestamp: datetime | str | None, to_timestamp: datetime | str | None) -> tuple[str, str]:
    to = _iso(to_timestamp, default=datetime.now(timezone.utc))
    if from_timestamp is None:
        if isinstance(to, str):
            to_datetime = datetime.fromisoformat(to.replace("Z", "+00:00"))
        else:
            to_datetime = to
        from_timestamp = to_datetime - DEFAULT_WINDOW
    return _iso(from_timestamp), to


def _filters(*, trace_id: str | None, session_id: str | None,
             name: str | None = None, generation: bool = False) -> list[dict[str, Any]]:
    filters: list[dict[str, Any]] = []
    if generation:
        filters.append({"column": "type", "operator": "=", "value": "GENERATION", "type": "string"})
    if trace_id:
        filters.append({"column": "traceId", "operator": "=", "value": trace_id, "type": "string"})
    if session_id:
        filters.append({"column": "sessionId", "operator": "=", "value": session_id, "type": "string"})
    if name:
        filters.append({"column": "name", "operator": "=", "value": name, "type": "string"})
    return filters


def _metrics(client: Any, query: dict[str, Any]) -> list[dict[str, Any]]:
    response = client.api.metrics.metrics(query=json.dumps(query))
    return list(response.data or [])


def _query(view: str, measures: list[dict[str, str]], filters: list[dict[str, Any]],
           from_timestamp: str, to_timestamp: str) -> dict[str, Any]:
    return {
        "view": view,
        "metrics": measures,
        "filters": filters,
        "fromTimestamp": from_timestamp,
        "toTimestamp": to_timestamp,
    }


def metrics_report(client: Any, *, trace_id: str | None = None,
                   session_id: str | None = None,
                   from_timestamp: datetime | str | None = None,
                   to_timestamp: datetime | str | None = None) -> dict[str, Any]:
    """Return native generation and custom score rows for one trace/session."""
    start, end = _range(from_timestamp, to_timestamp)
    generation_measures = [
        {"measure": "count", "aggregation": "count"},
        {"measure": "timeToFirstToken", "aggregation": "avg"},
        {"measure": "timeToFirstToken", "aggregation": "p50"},
        {"measure": "timeToFirstToken", "aggregation": "p95"},
        {"measure": "outputTokensPerSecond", "aggregation": "avg"},
        {"measure": "outputTokensPerSecond", "aggregation": "p50"},
        {"measure": "outputTokensPerSecond", "aggregation": "p95"},
    ]
    generation = _metrics(client, _query(
        "observations", generation_measures, _filters(trace_id=trace_id, session_id=session_id, generation=True),
        start, end,
    ))
    score_rows: dict[str, list[dict[str, Any]]] = {}
    for name in (
        "answer_ttft_seconds",
        "shortcut_ttft_seconds",
        "decode_tokens_per_second",
        "decode_tokens_per_second_avg",
        "answer_decode_tokens_per_second",
    ):
        measures = [
            {"measure": "count", "aggregation": "count"},
            {"measure": "value", "aggregation": "avg"},
            {"measure": "value", "aggregation": "p50"},
            {"measure": "value", "aggregation": "p95"},
        ]
        score_rows[name] = _metrics(client, _query(
            "scores-numeric", measures, _filters(trace_id=trace_id, session_id=session_id, name=name),
            start, end,
        ))
    status_rows = _metrics(client, _query(
        "scores-categorical", [{"measure": "count", "aggregation": "count"}],
        _filters(trace_id=trace_id, session_id=session_id, name="ttft_status"), start, end,
    ))
    tps_status_rows = _metrics(client, _query(
        "scores-categorical", [{"measure": "count", "aggregation": "count"}],
        _filters(trace_id=trace_id, session_id=session_id, name="tps_status"), start, end,
    ))
    return {
        "trace_id": trace_id,
        "session_id": session_id,
        "fromTimestamp": start,
        "toTimestamp": end,
        "units": {
            "generation_timeToFirstToken": "milliseconds",
            "generation_outputTokensPerSecond": "tokens/second",
            "answer_ttft_seconds": "seconds",
            "shortcut_ttft_seconds": "seconds",
            "decode_tokens_per_second": "tokens/second",
            "decode_tokens_per_second_avg": "tokens/second",
            "answer_decode_tokens_per_second": "tokens/second",
        },
        "generation": generation,
        "scores": score_rows,
        "ttft_status": status_rows,
        "tps_status": tps_status_rows,
    }


def trace_report(client: Any, trace_id: str, **kwargs: Any) -> dict[str, Any]:
    return metrics_report(client, trace_id=trace_id, **kwargs)


def session_report(client: Any, session_id: str, **kwargs: Any) -> dict[str, Any]:
    return metrics_report(client, session_id=session_id, **kwargs)


def experiment_report(client: Any, rows: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
    """Return local experiment aggregates plus native rows for each item trace."""
    return {
        "local": summarize_ttft(rows),
        "local_throughput": summarize_throughput(rows),
        "traces": [trace_report(client, row["trace_id"], **kwargs)
                   for row in rows if row.get("trace_id")],
    }


def main() -> None:
    import argparse
    from langfuse import Langfuse

    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--trace-id")
    target.add_argument("--session-id")
    parser.add_argument("--from-timestamp")
    parser.add_argument("--to-timestamp")
    args = parser.parse_args()
    client = Langfuse()
    report = metrics_report(client, trace_id=args.trace_id, session_id=args.session_id,
                            from_timestamp=args.from_timestamp, to_timestamp=args.to_timestamp)
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
