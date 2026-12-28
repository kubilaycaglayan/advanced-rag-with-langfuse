"""Execute the resolved agent pipeline with one result contract."""
from __future__ import annotations

import time
from typing import Any, Callable

from app.corpus_profiles import agent_prompt
from app.answering.streaming import current_answer_stream
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.execution import run_agent as run_graph_agent
from app.pipelines.resolver import ResolvedRun
from app.ttft import mark_shortcut, result_shortcut_source


def execute_question(question: str, resolved: ResolvedRun, collection: str,
        on_token: Callable[[str], None] | None = None, on_status: Callable[[str], None] | None = None,
        question_id: str | None = None, run_id: str | None = None) -> dict[str, Any]:
    def on_event(event: dict[str, Any]) -> None:
        if on_status and event.get("type") == "tool":
            on_status(f"searching · {event.get('name')}")
        elif on_status and event.get("type") == "turn":
            on_status("thinking")

    system_prompt = SYSTEM_PROMPT if resolved.corpus_id == "millennium" else agent_prompt()
    agent = run_graph_agent(question, collection, resolved.config,
                            settings=resolved.agent_settings, on_event=on_event,
                            system_prompt=system_prompt, pipeline_version=resolved.version,
                            question_id=question_id, run_id=run_id, include_index_metrics=True)
    evidence = list(agent.get("evidence") or [])
    citations = [label if str(label).startswith("[") else f"[{label}]" for label in agent.get("citations") or []]
    if on_status:
        on_status("answering")
    stream = current_answer_stream()
    if stream is not None:
        # Provider deltas, when available, are already live.  Otherwise finish()
        # emits one buffered token; if a draft was revised, it replaces the draft.
        stream.finish(agent["answer"])
    elif on_token:
        # Direct callers that do not use the HTTP stream retain the legacy replay.
        words = agent["answer"].split(" ")
        for index, word in enumerate(words):
            on_token(word + (" " if index < len(words) - 1 else ""))
            if index < len(words) - 1:
                time.sleep(0.04)
    result = {"question": question, "answer": agent["answer"], "citations": citations,
              "passage_ids": agent.get("passage_ids", []),
              "reranked": evidence, "candidates": evidence, "baseline": [],
              "evidence": "\n\n".join(f"[E{position}] {row.get('text', '')}" for position, row in enumerate(evidence, 1)),
              "generated_queries": [call.get("arguments", {}).get("query") for call in agent.get("trace", [])
                                    if call.get("arguments", {}).get("query")],
              "timings": {"agent_seconds": agent.get("latency_seconds")},
              "latency_seconds": agent.get("latency_seconds"),
              "query_transformation_model": resolved.config.query_transformation_model.name,
              "agent_provider": resolved.agent_settings.provider,
              "agent_model": agent.get("model", resolved.agent_settings.model),
              "agent_usage": agent.get("usage", {}),
              "engine": "agent", "mode": "agent", "tool_calls": agent.get("tool_calls"),
              "agent_stopped": agent.get("stopped"), "agent_trace": agent.get("trace", []),
              "answer_thinking": None, "translated_question": None,
              "name_completed_question": None, "low_confidence": None,
              "index_access_events": agent.get("index_access_events", []),
              "qdrant_requests": agent.get("qdrant_requests", []),
              "metrics_completeness_errors": agent.get("metrics_completeness_errors", []),
              "metrics_collection_ms": agent.get("metrics_collection_ms", 0.0),
              "index_metrics_parent_observation_id": agent.get("index_metrics_parent_observation_id")}
    result.update(resolved.version_fields)
    if result_shortcut_source(result) == "deterministic":
        # The answer is ready now; do not charge later serialization or
        # finalization work to the no-LLM shortcut latency.
        mark_shortcut("deterministic")
    return result
