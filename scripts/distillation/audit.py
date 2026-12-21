"""Measure tool-turn behavior directly from local Langfuse v2 generation outputs."""
import argparse
from collections import Counter
import json
from pathlib import Path

from langfuse import get_client


def audit_item(client, item):
    trace = item["trace_id"]
    # The early premise resolution path can complete with zero model calls.
    calls = item["output"]["agent_usage"].get("call_details", [])
    selection = [call for call in calls if call["purpose"] == "tool selection and answer"]
    page = client.api.observations.get_many(
        trace_id=trace, name="query agent model: tool selection and answer",
        fields="basic,io,usage", limit=100,
    )
    if len(page.data) != len(selection) or page.meta.cursor:
        raise ValueError(f"Incomplete generation trace {trace}")
    totals = Counter(questions=1, turns=len(selection))
    for span, call in zip(sorted(page.data, key=lambda s: s.start_time), selection, strict=True):
        message = json.loads(span.output) if isinstance(span.output, str) else span.output
        if span.usage_details["output"] != call["completion_tokens"]:
            raise ValueError(f"Token count mismatch in {trace}")
        tools = message.get("tool_calls") or []
        if tools:
            prose = bool((message.get("content") or "").strip())
            totals.update(tool_turns=1, tool_calls=len(tools), parallel=int(len(tools) > 1),
                          with_prose=int(prose), tool_turn_tokens=call["completion_tokens"])
    totals["with_tools"] = int(totals["tool_turns"] > 0)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    client = get_client()
    totals = Counter()
    runs = {}
    for path in args.results:
        run = json.loads(path.read_text())
        if run["status"] != "completed" or len(run["item_results"]) != run["dataset_item_count"]:
            raise ValueError(f"Incomplete run at {path}")
        counts = Counter()
        for item in run["item_results"]:
            counts.update(audit_item(client, item))
        runs[run["dataset_run_id"]] = dict(counts)
        totals.update(counts)
    with client.start_as_current_observation(
        name="v2.33 tool turn audit", as_type="span", input={"runs": list(runs)}
    ) as span:
        report = {"trace": span.trace_id, "runs": runs, "totals": dict(totals)}
        span.update(output=report)
        if totals["tool_turns"]:
            for key in ("with_prose", "parallel"):
                client.create_score(trace_id=span.trace_id, name=f"tool_turns_{key}_rate",
                                    value=totals[key] / totals["tool_turns"], data_type="NUMERIC")
    client.flush()
    print(json.dumps(report))


if __name__ == "__main__":
    main()
