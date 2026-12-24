"""End-to-end smoke test for Index Visualization Model Chat and Langfuse tracing."""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


TRACE_ID = re.compile(r"^[0-9a-f]{32}$")


def request_json(url: str, *, method: str = "GET", payload: dict | None = None, timeout: float = 30,
                headers: dict[str, str] | None = None) -> dict:
    body = json.dumps(payload).encode() if payload is not None else None
    request_headers = {"Accept": "application/json", **(headers or {})}
    if payload is not None:
        request_headers["Content-Type"] = "application/json"
    with urlopen(Request(url, data=body, method=method, headers=request_headers), timeout=timeout) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise RuntimeError(f"expected an object from {url}")
    return result


def streamed_model_chat(base_url: str, model: dict, question: str, comparison_id: str) -> tuple[dict, list[dict]]:
    request = Request(
        f"{base_url.rstrip('/')}/api/model-chat",
        data=json.dumps({"question": question, "model_id": model["id"],
                         "comparison_id": comparison_id}).encode(),
        method="POST",
        headers={"Accept": "application/x-ndjson", "Content-Type": "application/json"},
    )
    events = []
    try:
        with urlopen(request, timeout=960) as response:
            for line in response:
                if line.strip():
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        raise RuntimeError(f"{model['id']}: received a non-object stream event")
                    events.append(event)
    except HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"{model['id']}: Model Chat returned HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"{model['id']}: Model Chat is unreachable: {exc}") from exc
    completed = [event for event in events if event.get("type") == "done"]
    errors = [event for event in events if event.get("type") == "error"]
    if errors:
        raise RuntimeError(f"{model['id']}: stream error: {errors[-1]}")
    if not completed:
        raise RuntimeError(f"{model['id']}: stream ended without a done event")
    result = completed[-1].get("result")
    if not isinstance(result, dict) or not result.get("answer"):
        raise RuntimeError(f"{model['id']}: done event has no answer")
    if result.get("pipeline_version") != result.get("pipeline_version", ""):
        raise RuntimeError(f"{model['id']}: missing pipeline version")
    trace_id = result.get("trace_id")
    if not isinstance(trace_id, str) or not TRACE_ID.fullmatch(trace_id):
        raise RuntimeError(f"{model['id']}: missing Langfuse trace id in result")
    if result.get("agent_model") != model["model"]:
        raise RuntimeError(f"{model['id']}: selected model was not used: {result.get('agent_model')!r}")
    return result, events


def langfuse_observations(trace_id: str) -> list[dict]:
    base_url = os.getenv("LANGFUSE_BASE_URL", "http://127.0.0.1:28420").rstrip("/")
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "")
    if not public_key or not secret_key:
        raise RuntimeError("LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are required")
    token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
    query = urlencode({"traceId": trace_id, "limit": "100"})
    result = request_json(f"{base_url}/api/public/v2/observations?{query}",
                          headers={"Authorization": f"Basic {token}"})
    observations = result.get("data")
    if not isinstance(observations, list):
        raise RuntimeError(f"Langfuse returned no observations for {trace_id}")
    return [observation for observation in observations if isinstance(observation, dict)]


def wait_for_trace(trace_id: str, comparison_id: str, timeout: float = 45) -> dict:
    deadline = time.monotonic() + timeout
    last_error = "trace not visible yet"
    while time.monotonic() < deadline:
        try:
            observations = langfuse_observations(trace_id)
            root = next((item for item in observations
                         if item.get("isRootObservation") and item.get("name") == "rag ask"), None)
            if root:
                expected_session = f"model-comparison-{comparison_id}"
                metadata = root.get("metadata") or {}
                if (root.get("sessionId") == expected_session
                        or metadata.get("comparison_id") == comparison_id):
                    return root
                last_error = (f"root trace was not linked to comparison {comparison_id!r}: "
                              f"sessionId={root.get('sessionId')!r}, metadata={metadata!r}")
            else:
                last_error = "root rag ask observation not visible yet"
        except (HTTPError, OSError, RuntimeError) as exc:
            last_error = str(exc)
        time.sleep(1)
    raise RuntimeError(f"Langfuse trace verification timed out for {trace_id}: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--visualization-url", default=os.getenv("MODEL_CHAT_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--question", default="What is the central question raised by the indexed material?")
    parser.add_argument("--model-id", action="append", help="Run only this registered model id; repeatable")
    args = parser.parse_args()

    config = request_json(f"{args.visualization_url.rstrip('/')}/api/model-chat/config")
    pipeline = config.get("pipeline")
    models = config.get("models")
    if not isinstance(pipeline, str) or not pipeline:
        raise RuntimeError("Model Chat config has no pipeline")
    if not isinstance(models, list) or not models:
        raise RuntimeError("Model Chat config has no models")
    selected = [model for model in models if not args.model_id or model.get("id") in args.model_id]
    if len(selected) != len(args.model_id or selected):
        missing = sorted(set(args.model_id or ()) - {model.get("id") for model in selected})
        raise RuntimeError(f"unknown model id(s): {', '.join(missing)}")

    comparison_id = f"smoke-model-chat-{uuid.uuid4()}"
    results = []
    for model in selected:
        result, events = streamed_model_chat(args.visualization_url, model, args.question, comparison_id)
        if result.get("pipeline_version") != pipeline:
            raise RuntimeError(f"{model['id']}: expected pipeline {pipeline}, got {result.get('pipeline_version')}")
        root = wait_for_trace(result["trace_id"], comparison_id)
        results.append({"model_id": model["id"], "trace_id": result["trace_id"],
                        "pipeline": result["pipeline_version"], "events": len(events),
                        "langfuse_observation": root["id"]})

    print(json.dumps({"ok": True, "comparison_id": comparison_id, "models": results}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, HTTPError, URLError) as exc:
        raise SystemExit(f"SMOKE TEST FAILED: {exc}")
