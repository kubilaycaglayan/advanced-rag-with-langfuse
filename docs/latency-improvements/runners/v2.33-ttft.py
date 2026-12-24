"""Replay local Langfuse question traces on a warmed v2.33 API and score client timings."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen

from langfuse import get_client


def measure(port, payload):
    request = Request(f"http://127.0.0.1:{port}/ask/stream", data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    tokens = []
    trace_id = first = result = None
    started = perf_counter()
    with urlopen(request, timeout=300) as stream:
        for line in stream:
            elapsed = perf_counter() - started
            event = json.loads(line)
            if event["type"] == "trace":
                trace_id = event["trace_id"]
            elif event["type"] == "error":
                raise RuntimeError(event["detail"])
            elif event["type"] == "token":
                if first is None:
                    first = elapsed
                tokens.append(event["text"])
            elif event["type"] == "done":
                result = event["result"]
                break

    if not result or first is None or not trace_id or trace_id != result["trace_id"]:
        raise RuntimeError("Missing or mismatched trace, token or done event")
    if result["answer_cache_status"] != "bypassed" or "".join(tokens) != result["answer"]:
        raise RuntimeError(f"Cache bypass or streamed answer mismatch in {trace_id}")
    return result, {"client_ttft_seconds": first, "client_done_seconds": elapsed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18139)
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--session", required=True, help="New session ID for the replay")
    parser.add_argument("traces", nargs="+", help="Source trace IDs in replay order")
    args = parser.parse_args()
    settings = json.loads(args.settings.read_text()) if args.settings else {}
    client = get_client()
    for source in args.traces:
        page = client.api.observations.get_many(trace_id=source, name="rag ask", fields="basic,io",
                                                limit=2)
        if len(page.data) != 1:
            raise ValueError(f"Expected one rag ask observation for {source}")
        question = json.loads(page.data[0].input)["question"]
        result, timings = measure(args.port, {"pipeline": "v2.33", "cache_mode": "bypass",
                                              "question": question, "settings": settings,
                                              "session_id": args.session})
        for name, value in timings.items():
            client.create_score(trace_id=result["trace_id"], name=name, value=value,
                                data_type="NUMERIC", metadata={"source_trace": source})
        client.flush()
        print(json.dumps({"source": source, "trace": result["trace_id"], "pipeline": result["pipeline_id"],
                          "agent_seconds": result["latency_seconds"], "calls": result["agent_usage"]["calls"],
                          "citations": len(result["citations"]), **timings}), flush=True)


if __name__ == "__main__":
    main()
