"""Validate the active corpus and record local-only v2.33 data collection."""
import os
import time
from contextlib import contextmanager
from urllib.parse import urlparse

from langfuse import get_client, propagate_attributes

from app.corpus_config import langfuse_project
from app.experiments.telemetry import _flush_client
from app.indexing.passages import validate_index
from app.pipelines.resolver import resolve


def teacher_run():
    for key in ("OLLAMA_URL", "EVALUATOR_OLLAMA_URL", "LANGFUSE_BASE_URL"):
        if urlparse(os.environ[key]).hostname != "127.0.0.1":
            raise ValueError(f"Expected a local {key}")
    run = resolve("v2.33")
    settings = run.agent_settings
    if (settings.provider, settings.model, settings.think) != ("ollama", "qwen4:35b-a3b", False):
        raise ValueError("Unexpected teacher configuration")
    client = get_client()
    if [p.name for p in client.api.projects.get().data] != [langfuse_project()]:
        raise RuntimeError("Credentials do not select the active corpus project")
    validate_index(run.index["collection"], run.config)
    return run, client


@contextmanager
def measured(client, session, stage, inputs):
    name = "v2.33 distillation " + stage
    with (
        client.start_as_current_observation(name=name, as_type="span", input=inputs) as span,
        propagate_attributes(session_id=session, tags=["v2.33", "distillation", stage]),
    ):
        yield span
    error = _flush_client(client).get("error")
    if error:
        raise RuntimeError(error)
    # Confirm ingestion before treating a generated example as completed.
    for _ in range(10):
        page = client.api.observations.get_many(trace_id=span.trace_id, name=name, fields="basic", limit=2)
        if any(entry.id == span.id for entry in page.data):
            return
        time.sleep(0.5)
    raise RuntimeError(f"Missing Langfuse {stage} observation for {span.trace_id}")
