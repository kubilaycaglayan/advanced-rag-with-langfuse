import asyncio
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import requests

from app.answering.streaming import AnswerStream, answer_stream, current_answer_stream
from app.answering.execution import execute_question
from app.answering.interactive import _finish_ask
from app.api.questions import ask_stream
from app.api.schemas import AskRequest
from app.experiments.full_corpus_baseline import _ollama_stream_chat
from app.experiments import direct_baseline as direct_baseline_module
from app.experiments import full_corpus_baseline as full_corpus_module
from app.models.agent import _agent_chat, _tracked_agent_chat
from app.models.agent_context import record_request
from app.agent.state import AgentSettings
from app.pipelines.config import ResolvedPipelineConfig
from app.ttft import (
    GenerationMeasurement, RequestTTFT, Timestamp, experiment_throughput_evaluator,
    experiment_throughput_run_evaluator, experiment_ttft_evaluator,
    experiment_ttft_run_evaluator, finalize_experiment_result, mark_replay_result, mark_shortcut,
    score_current_result, summarize_throughput,
    summarize_ttft, ttft_request, current_ttft,
)
from app.ttft_report import session_report


UTC = datetime(2026, 1, 1, tzinfo=timezone.utc)


def ts(seconds: float) -> Timestamp:
    return Timestamp(seconds, UTC + timedelta(seconds=seconds))


class Observation:
    def __init__(self, observation_id="generation-1"):
        self.id = observation_id
        self.updates = []
        self.metadata = {}

    def update(self, **kwargs):
        self.updates.append(kwargs)
        if "metadata" in kwargs:
            # Model the SDK update contract: the supplied mapping replaces the
            # previous metadata mapping rather than merging it implicitly.
            self.metadata = dict(kwargs["metadata"] or {})


class Response:
    def __init__(self, lines=(), payload=None, headers=None, ok=True, status_code=200):
        self.lines = list(lines)
        self.payload = payload or {}
        self.headers = dict(headers or {})
        self.ok = ok
        self.status_code = status_code
        self.closed = False

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload

    def iter_lines(self, decode_unicode=False):
        yield from self.lines

    def close(self):
        self.closed = True


class RequestTTFTTests(unittest.TestCase):
    def test_measured_generation_uses_request_and_agent_clocks(self):
        observation = Observation()
        request = RequestTTFT(ts(100), "experiment_task", measurement_streaming=True)
        request.mark_agent_started(ts(102))
        generation = GenerationMeasurement(observation, "forced answer", ts(101), request)
        request.generations.append(generation)
        with patch("app.ttft.timestamp", return_value=ts(105)):
            generation.on_content("Hello", streamed=True)
        generation.finish({"message": {"content": "Hello", "tool_calls": []}})

        summary = request.finalize("Hello")

        self.assertEqual(summary["answer_ttft_seconds"], 5.0)
        self.assertEqual(summary["agent_ttft_seconds"], 3.0)
        self.assertEqual(summary["ttft_status"], "measured")
        self.assertEqual(summary["ttft_generation_id"], "generation-1")
        self.assertEqual(observation.updates[0]["completion_start_time"], ts(105).utc)
        self.assertTrue(any("generation_ttft_seconds" in update.get("metadata", {})
                            for update in observation.updates))

    def test_buffered_generation_is_not_live_ttft(self):
        observation = Observation()
        request = RequestTTFT(ts(100), "experiment_task", measurement_streaming=True)
        generation = GenerationMeasurement(observation, "forced answer", ts(101), request)
        request.generations.append(generation)
        generation.on_content("Hello", streamed=False)
        generation.finish({"message": {"content": "Hello", "tool_calls": []}})

        summary = request.finalize("Hello")

        self.assertEqual(summary["ttft_status"], "buffered")
        self.assertIsNone(summary["answer_ttft_seconds"])
        self.assertFalse(any("completion_start_time" in update for update in observation.updates))

    def test_only_exact_live_candidate_is_measured(self):
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            stream = AnswerStream(lambda event: None)
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.start_candidate()
                stream.token("Hello")
            stream.finish("Hello")
            self.assertEqual(request.finalize("Hello")["answer_ttft_seconds"], 5.0)

        with ttft_request(clock_start="http_request", started=ts(100)) as revised_request:
            revised = AnswerStream(lambda event: None)
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                revised.start_candidate()
                revised.token("Hello")
            revised.finish("Hello [E1]")
            summary = revised_request.finalize("Hello [E1]", stopped="content")
            self.assertEqual(summary["ttft_status"], "buffered")
            self.assertIsNone(summary["answer_ttft_seconds"])

    def test_citation_rewrite_preserves_live_stream_ttft(self):
        events = []
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            stream = AnswerStream(events.append)
            stream.start_candidate()
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.token("Ada wrote it [xxxxxxxx]")
            stream.finish("Ada wrote it [E1]")
            summary = request.finalize("Ada wrote it [E1]")
        self.assertEqual(summary["ttft_status"], "measured")
        self.assertEqual(summary["answer_ttft_seconds"], 5.0)
        self.assertEqual(events[-1], {"type": "answer_replace", "text": "Ada wrote it [E1]"})

    def test_trailing_citation_list_removal_preserves_live_ttft(self):
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            stream = AnswerStream(lambda event: None)
            stream.start_candidate()
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.token("Ada wrote it [aaaaaaaa]\n[bbbbbbbb]")
            stream.finish("Ada wrote it [E1]")
            summary = request.finalize("Ada wrote it [E1]")
        self.assertEqual(summary["ttft_status"], "measured")
        self.assertEqual(summary["answer_ttft_seconds"], 5.0)

    def test_measurement_fallback_matches_citation_rewrite(self):
        request = RequestTTFT(ts(100), "experiment_task", measurement_streaming=True)
        generation = GenerationMeasurement(Observation(), "forced answer", ts(101), request)
        request.generations.append(generation)
        with patch("app.ttft.timestamp", return_value=ts(105)):
            generation.on_content("Ada wrote it [aaaaaaaa]", streamed=True)
        generation.finish({"message": {"content": "Ada wrote it [aaaaaaaa]", "tool_calls": []}})
        summary = request.finalize("Ada wrote it [E1]")
        self.assertEqual(summary["ttft_status"], "measured")
        self.assertEqual(summary["answer_ttft_seconds"], 5.0)
        self.assertEqual(summary["ttft_generation_id"], "generation-1")

    def test_citation_cleanup_preserves_stream_ttft(self):
        raw = "Ada wrote it [aaaaaaaa] [bbbbbbbb]. Bea [aaaaaaaa]."
        final = "Ada wrote it [E1] . Bea [E1]."
        events = []
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            stream = AnswerStream(events.append)
            stream.start_candidate()
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.token(raw)
            stream.finish(final)
            summary = request.finalize(final)
        self.assertEqual(summary["ttft_status"], "measured")
        self.assertEqual(summary["answer_ttft_seconds"], 5.0)
        self.assertEqual(events[-1], {"type": "answer_replace", "text": final})

    def test_citation_cleanup_preserves_measurement_fallback_ttft(self):
        raw = "Ada wrote it [aaaaaaaa] [bbbbbbbb]. Bea [aaaaaaaa]."
        final = "Ada wrote it [E1] . Bea [E1]."
        request = RequestTTFT(ts(100), "experiment_task", measurement_streaming=True)
        generation = GenerationMeasurement(Observation(), "forced answer", ts(101), request)
        request.generations.append(generation)
        with patch("app.ttft.timestamp", return_value=ts(105)):
            generation.on_content(raw, streamed=True)
        generation.finish({"message": {"content": raw, "tool_calls": []}})
        summary = request.finalize(final)
        self.assertEqual(summary["ttft_status"], "measured")
        self.assertEqual(summary["answer_ttft_seconds"], 5.0)
        self.assertEqual(summary["ttft_generation_id"], "generation-1")

    def test_citation_addition_is_still_buffered(self):
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            stream = AnswerStream(lambda event: None)
            stream.start_candidate()
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.token("Ada wrote it [aaaaaaaa]")
            stream.finish("Ada wrote it [E1] [E2]")
            summary = request.finalize("Ada wrote it [E1] [E2]")
        self.assertEqual(summary["ttft_status"], "buffered")
        self.assertIsNone(summary["answer_ttft_seconds"])

    def test_substantive_revision_is_still_buffered(self):
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            stream = AnswerStream(lambda event: None)
            stream.start_candidate()
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.token("Ada wrote it [aaaaaaaa]")
            stream.finish("Bea wrote it [E1]")
            summary = request.finalize("Bea wrote it [E1]")
        self.assertEqual(summary["ttft_status"], "buffered")
        self.assertIsNone(summary["answer_ttft_seconds"])

    def test_live_answer_is_not_linked_to_a_buffered_generation(self):
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            generation = GenerationMeasurement(Observation("buffered-generation"), "forced answer", ts(101), request)
            request.generations.append(generation)
            generation.on_content("Hello", streamed=False)
            generation.finish({"message": {"content": "Hello", "tool_calls": []}})
            stream = AnswerStream(lambda event: None)
            stream.start_candidate()
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.token("Hello")
            stream.finish("Hello")
            summary = request.finalize("Hello")
        self.assertEqual(summary["ttft_status"], "measured")
        self.assertIsNone(summary["ttft_generation_id"])

    def test_buffered_fallback_cannot_be_promoted_by_token_callback(self):
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            stream = AnswerStream(lambda event: None)
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.start_candidate()
                stream.token("Hello")
            stream.mark_buffered()
            stream.finish("Hello")
            summary = request.finalize("Hello", stopped="content")
            self.assertEqual(summary["ttft_status"], "buffered")
            self.assertIsNone(summary["answer_ttft_seconds"])

    def test_submit_answer_completion_is_classified_separately(self):
        request = RequestTTFT(ts(100), "experiment_task")
        summary = request.finalize("answer", stopped="submit")
        self.assertEqual(summary["ttft_status"], "submit_answer_buffered")
        self.assertIsNone(summary["answer_ttft_seconds"])

    def test_cache_shortcut_is_separate_from_model_ttft(self):
        request = RequestTTFT(ts(100), "http_request")
        request.set_shortcut("cache", ts(103), delivery="stream")
        summary = request.finalize("cached")
        self.assertEqual(summary["ttft_status"], "no_llm_shortcut")
        self.assertEqual(summary["ttft_source"], "cache")
        self.assertEqual(summary["shortcut_ttft_seconds"], 3.0)
        self.assertIsNone(summary["answer_ttft_seconds"])

    def test_empty_agent_usage_is_a_deterministic_shortcut(self):
        request = RequestTTFT(ts(100), "experiment_task")
        result = {"answer": "deterministic", "agent_usage": {}}
        with patch("app.ttft.timestamp", return_value=ts(104)):
            finalize_experiment_result(result, request, None)
        self.assertEqual(result["ttft_status"], "no_llm_shortcut")
        self.assertEqual(result["ttft_source"], "deterministic")
        self.assertEqual(result["shortcut_ttft_seconds"], 4.0)
        self.assertIsNone(result["answer_ttft_seconds"])

        partial_request = RequestTTFT(ts(100), "experiment_task")
        partial = {"answer": "model", "agent_usage": {"provider": "ollama"}}
        finalize_experiment_result(partial, partial_request, None)
        self.assertEqual(partial["ttft_status"], "buffered")
        self.assertIsNone(partial["shortcut_ttft_seconds"])

    def test_first_shortcut_timestamp_is_retained(self):
        with ttft_request(clock_start="http_request", started=ts(100)) as request:
            with patch("app.ttft.timestamp", return_value=ts(103)):
                mark_shortcut("cache")
            with patch("app.ttft.timestamp", return_value=ts(105)):
                mark_shortcut("deterministic")
            summary = request.finalize("cached")
        self.assertEqual(summary["ttft_source"], "cache")
        self.assertEqual(summary["shortcut_ttft_seconds"], 3.0)

    def test_interactive_status_is_scored_when_no_numeric_ttft_exists(self):
        client = SimpleNamespace(score_current_span=Mock())
        score_current_result(client, {"ttft_status": "buffered"})
        client.score_current_span.assert_called_once()
        score = client.score_current_span.call_args.kwargs
        self.assertEqual(score["name"], "ttft_status")
        self.assertEqual(score["value"], "buffered")
        self.assertEqual(score["data_type"], "CATEGORICAL")

    def test_replay_marker_removes_old_measurements(self):
        result = mark_replay_result({
            "answer": "saved", "answer_ttft_seconds": 2.0,
            "timings": {"answer_ttft_seconds": 2.0, "agent_seconds": 4.0},
        }, source_trace_id="trace-1")
        self.assertEqual(result["ttft_status"], "not_applicable_replay")
        self.assertIsNone(result["answer_ttft_seconds"])
        self.assertNotIn("answer_ttft_seconds", result["timings"])
        self.assertEqual(result["source_trace_id"], "trace-1")

    def test_experiment_finalizer_does_not_score_task_span(self):
        client = SimpleNamespace(update_current_span=Mock(), score_current_span=Mock())
        request = RequestTTFT(ts(100), "experiment_task", measurement_streaming=True)
        result = {"answer": "Hello", "agent_stopped": "content"}
        finalize_experiment_result(result, request, client)
        client.update_current_span.assert_called_once()
        metadata = client.update_current_span.call_args.kwargs["metadata"]
        self.assertEqual(list(metadata.keys()), ["ttft_json"])
        self.assertEqual(json.loads(metadata["ttft_json"])["ttft_status"], "buffered")
        client.score_current_span.assert_not_called()
        self.assertEqual(experiment_ttft_evaluator(output=result)["name"], "ttft_status")

    def test_evaluator_emits_one_numeric_or_status_score(self):
        numeric = experiment_ttft_evaluator(output={
            "answer_ttft_seconds": 1.25, "ttft_status": "measured",
        })
        self.assertEqual(numeric["name"], "answer_ttft_seconds")
        self.assertEqual(numeric["value"], 1.25)
        status = experiment_ttft_evaluator(output={"ttft_status": "buffered"})
        self.assertEqual(status["name"], "ttft_status")
        self.assertEqual(status["data_type"], "CATEGORICAL")

    def test_summary_separates_answer_and_shortcut_values(self):
        rows = [
            {"output": {"answer_ttft_seconds": 1.0, "ttft_status": "measured"}},
            {"output": {"answer_ttft_seconds": 2.0, "ttft_status": "measured"}},
            {"output": {"answer_ttft_seconds": 100.0, "ttft_status": "measured"}},
            {"output": {"shortcut_ttft_seconds": 4.0, "ttft_status": "no_llm_shortcut"}},
        ]
        summary = summarize_ttft(rows)
        self.assertEqual(summary["answer"]["count"], 3)
        self.assertEqual(summary["answer"]["p50_seconds"], 2.0)
        self.assertEqual(summary["answer"]["p95_seconds"], 100.0)
        self.assertEqual(summary["shortcut"]["count"], 1)
        self.assertEqual(summary["shortcut"]["missing_count"], 3)

    def test_run_evaluator_accepts_sdk_rows_and_emits_aggregates(self):
        rows = [
            SimpleNamespace(output={"answer_ttft_seconds": 1.0, "ttft_status": "measured",
                                    "ttft_source": "provider_stream"}),
            SimpleNamespace(output={"answer_ttft_seconds": 3.0, "ttft_status": "measured",
                                    "ttft_source": "provider_stream"}),
            SimpleNamespace(output={"shortcut_ttft_seconds": 4.0, "ttft_status": "no_llm_shortcut",
                                    "ttft_source": "cache"}),
        ]
        scores = {score["name"]: score for score in experiment_ttft_run_evaluator(item_results=rows)}
        self.assertEqual(scores["ttft_answer_mean_seconds"]["value"], 2.0)
        self.assertEqual(scores["ttft_answer_p50_seconds"]["value"], 1.0)
        self.assertEqual(scores["ttft_answer_p95_seconds"]["value"], 3.0)
        self.assertEqual(scores["ttft_shortcut_mean_seconds"]["value"], 4.0)
        self.assertEqual(scores["ttft_answer_count"]["value"], 2)
        self.assertEqual(scores["ttft_shortcut_count"]["value"], 1)
        self.assertEqual(scores["ttft_question_count"]["value"], 3)
        self.assertEqual(json.loads(scores["ttft_status_counts"]["value"]),
                         {"measured": 2, "no_llm_shortcut": 1})
        self.assertEqual(scores["ttft_status_counts"]["data_type"], "CATEGORICAL")

    def test_run_evaluator_omits_missing_numeric_aggregates(self):
        scores = {score["name"]: score for score in experiment_ttft_run_evaluator(item_results=[])}
        self.assertNotIn("ttft_answer_mean_seconds", scores)
        self.assertNotIn("ttft_shortcut_p95_seconds", scores)
        self.assertEqual(scores["ttft_question_count"]["value"], 0)
        self.assertEqual(json.loads(scores["ttft_status_counts"]["value"]), {})


class InteractiveTTFTTests(unittest.TestCase):
    def finish(self, result):
        client = SimpleNamespace(score_current_span=Mock())
        with patch("app.answering.interactive.langfuse_enabled", return_value=True), \
             patch("app.answering.interactive.get_client", return_value=client):
            _finish_ask(result, Observation())
        return client

    def test_buffered_ask_gets_status_score_but_no_numeric_ttft(self):
        with ttft_request(clock_start="http_request", started=ts(100)):
            result = {"answer": "Hello", "citations": [], "agent_usage": {"calls": 1}}
            client = self.finish(result)
        self.assertEqual(result["ttft_status"], "buffered")
        self.assertIsNone(result["answer_ttft_seconds"])
        scores = {call.kwargs["name"]: call.kwargs for call in client.score_current_span.call_args_list}
        self.assertIn("ttft_status", scores)
        self.assertEqual(scores["ttft_status"]["data_type"], "CATEGORICAL")

    def test_live_streamed_ask_gets_one_numeric_score(self):
        obs = Observation()
        with ttft_request(clock_start="http_request", started=ts(100)):
            stream = AnswerStream(lambda event: None)
            stream.start_candidate()
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.token("Hello")
            stream.finish("Hello")
            result = {"answer": "Hello", "citations": [], "agent_usage": {"calls": 1}}
            client = SimpleNamespace(score_current_span=Mock())
            with patch("app.answering.interactive.langfuse_enabled", return_value=True), \
                 patch("app.answering.interactive.get_client", return_value=client):
                _finish_ask(result, obs)
        self.assertEqual(result["ttft_status"], "measured")
        self.assertEqual(result["answer_ttft_seconds"], 5.0)
        self.assertEqual(list(obs.updates[-1]["metadata"].keys()), ["ttft_json"])
        self.assertEqual(float(json.loads(obs.updates[-1]["metadata"]["ttft_json"])["answer_ttft_seconds"]), 5.0)
        scores = {call.kwargs["name"]: call.kwargs for call in client.score_current_span.call_args_list}
        self.assertIn("answer_ttft_seconds", scores)
        self.assertEqual(scores["answer_ttft_seconds"]["data_type"], "NUMERIC")

    def test_execute_question_citation_rewrite_keeps_live_ttft(self):
        resolved = SimpleNamespace(
            corpus_id="other", version="test",
            agent_settings=AgentSettings(provider="ollama", model="test"),
            config=ResolvedPipelineConfig(), version_fields={},
        )

        def agent(*args, **kwargs):
            stream = current_answer_stream()
            stream.start_candidate()
            stream.token("Ada wrote it [aaaaaaaa]")
            return {"answer": "Ada wrote it [E1]", "evidence": [], "trace": [],
                    "latency_seconds": 1.0, "usage": {"calls": 1}, "stopped": "content"}

        with ttft_request(clock_start="http_request", started=ts(100)) as request, \
             answer_stream(lambda event: None), \
             patch("app.answering.execution.run_graph_agent", side_effect=agent), \
             patch("app.answering.execution.agent_prompt", return_value="system"), \
             patch("app.answering.streaming.timestamp", return_value=ts(105)):
            result = execute_question("Q", resolved, "fixture")
            summary = request.finalize(result["answer"], stopped=result.get("agent_stopped"))

        self.assertEqual(result["answer"], "Ada wrote it [E1]")
        self.assertEqual(summary["ttft_status"], "measured")
        self.assertEqual(summary["answer_ttft_seconds"], 5.0)

    def test_submit_answer_replacement_is_not_live_ttft(self):
        with ttft_request(clock_start="http_request", started=ts(100)):
            stream = AnswerStream(lambda event: None)
            stream.start_candidate()
            with patch("app.answering.streaming.timestamp", return_value=ts(105)):
                stream.token("draft")
            stream.replace("final")
            stream.finish("final")
            result = {"answer": "final", "citations": [], "agent_usage": {"calls": 1},
                      "agent_stopped": "submit"}
            client = self.finish(result)
        self.assertEqual(result["ttft_status"], "submit_answer_buffered")
        self.assertIsNone(result["answer_ttft_seconds"])
        scores = {call.kwargs["name"]: call.kwargs for call in client.score_current_span.call_args_list}
        self.assertIn("ttft_status", scores)


class ProviderTTFTTests(unittest.TestCase):
    def test_measurement_streaming_enables_ollama_without_token_callback(self):
        response = Response([
            json.dumps({"message": {"content": "Hello"}}),
            json.dumps({"done": True, "prompt_eval_count": 2, "eval_count": 1}),
        ])
        content = []
        settings = AgentSettings(provider="ollama", model="test")
        with patch("app.models.agent.requests.post", return_value=response) as post:
            _agent_chat([{"role": "user", "content": "Q"}], None, settings,
                        on_content=lambda text, *, streamed: content.append((text, streamed)),
                        stream_for_measurement=True)
        self.assertTrue(post.call_args.kwargs["json"]["stream"])
        self.assertEqual(content, [("Hello", True)])

    def test_non_measurement_fallback_marks_buffered_content(self):
        response = Response(payload={"message": {"content": "Buffered", "tool_calls": []}})
        content = []
        settings = AgentSettings(provider="ollama", model="test")
        with patch("app.models.agent.requests.post", return_value=response) as post:
            _agent_chat([{"role": "user", "content": "Q"}], None, settings,
                        on_content=lambda text, *, streamed: content.append((text, streamed)),
                        stream_for_measurement=False)
        self.assertFalse(post.call_args.kwargs["json"]["stream"])
        self.assertEqual(content, [("Buffered", False)])

    def test_measurement_only_stream_failure_falls_back_without_losing_answer(self):
        response = Response(payload={"message": {"content": "Fallback", "tool_calls": []}})
        content = []
        settings = AgentSettings(provider="ollama", model="test")
        with patch("app.models.agent.requests.post",
                   side_effect=[requests.exceptions.ConnectionError("down"), response]) as post:
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings,
                                 on_content=lambda text, *, streamed: content.append((text, streamed)),
                                 stream_for_measurement=True)
        self.assertEqual(result["message"]["content"], "Fallback")
        self.assertEqual(content, [("Fallback", False)])
        self.assertEqual(post.call_count, 2)
        self.assertFalse(post.call_args.kwargs["json"]["stream"])

    def test_full_corpus_streamer_ignores_thinking_for_ttft(self):
        response = Response([
            json.dumps({"message": {"thinking": "reasoning", "content": "Answer"}}),
            json.dumps({"done": True}),
        ])
        content = []
        with patch("app.experiments.full_corpus_baseline.requests.post", return_value=response):
            _ollama_stream_chat("http://ollama", {"model": "test"},
                                on_content=lambda text, *, streamed: content.append((text, streamed)))
        self.assertEqual(content, [("Answer", True)])

    def test_tracked_agent_chat_preserves_native_and_custom_ttft_metadata(self):
        observation = Observation()
        settings = AgentSettings(provider="ollama", model="test")
        state = SimpleNamespace(settings=settings, usage={}, turns=1)

        def chat(*args, **kwargs):
            messages = [{"role": "user", "content": "Q"}]
            record_request({"model": "test", "messages": messages}, messages, settings, "ollama")
            kwargs["on_content"]("Hello", streamed=True)
            return {
                "message": {"content": "Hello", "tool_calls": []},
                "prompt_eval_count": 2,
                "eval_count": 1,
            }

        with ttft_request(clock_start="experiment_task", started=ts(100), measurement_streaming=True), \
             patch("app.models.agent.observation", side_effect=lambda *args, **kwargs: nullcontext(observation)), \
             patch("app.models.agent._agent_chat", side_effect=chat):
            _tracked_agent_chat(state, [{"role": "user", "content": "Q"}], None, "forced answer")

        self.assertTrue(any("completion_start_time" in update for update in observation.updates))
        final_metadata = observation.updates[-1]["metadata"]
        self.assertEqual(final_metadata["provider"], "ollama")
        self.assertEqual(final_metadata["purpose"], "forced answer")
        self.assertEqual(final_metadata["request_endpoint"], "ollama")
        self.assertEqual(final_metadata["ttft_generation_status"], "measured")
        self.assertEqual(final_metadata["ttft_generation_id"], "generation-1")
        request_update = next(update for update in observation.updates
                              if update.get("metadata", {}).get("request_endpoint") == "ollama")
        self.assertIn("ttft_generation_status", request_update["metadata"])

    def test_request_metadata_survives_generation_error_finalization(self):
        observation = Observation()
        settings = AgentSettings(provider="ollama", model="test")
        state = SimpleNamespace(settings=settings, usage={}, turns=1)
        messages = [{"role": "user", "content": "Q"}]

        def chat(*args, **kwargs):
            record_request({"model": "test", "messages": messages}, messages, settings, "ollama")
            kwargs["on_content"]("Hello", streamed=True)
            raise RuntimeError("provider failed")

        with ttft_request(clock_start="experiment_task", started=ts(100), measurement_streaming=True), \
             patch("app.models.agent.observation", side_effect=lambda *args, **kwargs: nullcontext(observation)), \
             patch("app.models.agent._agent_chat", side_effect=chat):
            with self.assertRaisesRegex(RuntimeError, "provider failed"):
                _tracked_agent_chat(state, messages, None, "forced answer")

        self.assertEqual(observation.metadata["request_endpoint"], "ollama")
        self.assertEqual(observation.metadata["provider"], "ollama")
        self.assertEqual(observation.metadata["ttft_generation_status"], "error")

    def test_verification_does_not_buffer_the_answer_candidate(self):
        settings = AgentSettings(provider="ollama", model="test")
        state = SimpleNamespace(settings=settings, usage={}, turns=1)
        observations = [Observation("answer-generation"), Observation("verification-generation")]
        replies = iter([("Ada wrote it [aaaaaaaa]", True), ("verification", False)])

        def chat(*args, **kwargs):
            text, streamed = next(replies)
            kwargs["on_content"](text, streamed=streamed)
            if streamed and kwargs.get("on_token"):
                kwargs["on_token"](text)
            return {
                "message": {"content": text, "tool_calls": []},
                "prompt_eval_count": 1, "eval_count": 1,
            }

        with ttft_request(clock_start="http_request", started=ts(100)) as request, \
             answer_stream(lambda event: None), \
             patch("app.models.agent.observation",
                   side_effect=lambda *args, **kwargs: nullcontext(observations.pop(0))), \
             patch("app.models.agent._agent_chat", side_effect=chat):
            _tracked_agent_chat(state, [{"role": "user", "content": "Q"}], None, "forced answer")
            _tracked_agent_chat(state, [{"role": "user", "content": "Q"}], None, "submission verification")
            current_answer_stream().finish("Ada wrote it [aaaaaaaa]")
            summary = request.finalize("Ada wrote it [aaaaaaaa]")

        self.assertEqual(summary["ttft_status"], "measured")
        self.assertEqual(summary["ttft_generation_id"], "answer-generation")

    def test_streaming_handler_propagates_request_clock_to_worker(self):
        seen = []
        slot = SimpleNamespace(close=lambda: None)

        def run(request, prepared, **kwargs):
            seen.append(current_ttft().clock_start)
            return {"answer": "Hello", "citations": []}

        with patch("app.api.questions._prepare_ask", return_value={}), \
             patch("app.api.questions._reserve_ask_slot", return_value=slot), \
             patch("app.api.questions._run_ask", side_effect=run):
            response = ask_stream(AskRequest(question="Q"))

            async def collect():
                return [json.loads(chunk) async for chunk in response.body_iterator]

            asyncio.run(collect())
        self.assertEqual(seen, ["http_request"])


class BaselineTTFTTests(unittest.TestCase):
    def test_direct_baseline_preserves_generation_metadata_and_measures_stream(self):
        observation = Observation()
        settings = AgentSettings(provider="ollama", model="test")

        def chat(*args, **kwargs):
            kwargs["on_content"]("Hello", streamed=True)
            return {
                "message": {"content": "Hello", "tool_calls": []},
                "provider_usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
            }

        with ttft_request(clock_start="experiment_task", started=ts(100), measurement_streaming=True) as request, \
             patch.object(direct_baseline_module, "observation",
                          side_effect=lambda *args, **kwargs: nullcontext(observation)), \
             patch.object(direct_baseline_module, "_agent_chat", side_effect=chat):
            result = direct_baseline_module._answer(
                "Q", titles=["Book"], author="Author", settings=settings, client=SimpleNamespace()
            )
            summary = request.finalize(result["answer"])

        self.assertEqual(result["answer"], "Hello")
        self.assertIsNotNone(summary["answer_ttft_seconds"])
        self.assertTrue(any("completion_start_time" in update for update in observation.updates))
        self.assertEqual(observation.metadata["provider"], "ollama")
        self.assertFalse(observation.metadata["retrieval"])
        self.assertEqual(observation.metadata["ttft_generation_status"], "measured")
        self.assertIn("latency_seconds", observation.metadata)

    def test_full_corpus_baseline_preserves_metadata_and_excludes_thinking(self):
        observation = Observation()
        corpus_summary = {
            "document_count": 1, "total_words": 1, "total_chars": 1,
            "system_prompt_sha256": "sha", "documents": [],
        }
        model_config = {"model": "test", "num_ctx": 100, "think": False,
                        "read_timeout_seconds": 1}

        def stream(*args, **kwargs):
            kwargs["on_content"]("Hello", streamed=True)
            return {
                "message": {"content": "Hello", "thinking": "reasoning"},
                "prompt_eval_count": 2, "eval_count": 1,
            }

        with ttft_request(clock_start="experiment_task", started=ts(100), measurement_streaming=True) as request, \
             patch.object(full_corpus_module, "observation",
                          side_effect=lambda *args, **kwargs: nullcontext(observation)), \
             patch.object(full_corpus_module, "_ollama_stream_chat", side_effect=stream):
            result = full_corpus_module._answer(
                "Q", system_prompt="system", system_instruction="system",
                corpus_summary=corpus_summary, model_config=model_config,
                ollama_url="http://ollama", client=SimpleNamespace(),
            )
            summary = request.finalize(result["answer"])

        self.assertEqual(result["answer"], "Hello")
        self.assertEqual(result["thinking_chars"], len("reasoning"))
        self.assertIsNotNone(summary["answer_ttft_seconds"])
        self.assertTrue(any("completion_start_time" in update for update in observation.updates))
        self.assertTrue(observation.metadata["full_corpus_context"])
        self.assertEqual(observation.metadata["ttft_generation_status"], "measured")
        self.assertEqual(observation.metadata["thinking_chars"], len("reasoning"))


class MetricsReportTests(unittest.TestCase):
    def test_session_report_filters_generation_and_score_queries(self):
        queries = []

        class Metrics:
            def metrics(self, *, query):
                queries.append(json.loads(query))
                return SimpleNamespace(data=[{"value": 123}])

        client = SimpleNamespace(api=SimpleNamespace(metrics=Metrics()))
        report = session_report(client, "session-1",
                                from_timestamp="2026-01-01T00:00:00Z",
                                to_timestamp="2026-01-02T00:00:00Z")
        self.assertEqual(len(queries), 8)
        self.assertEqual(queries[0]["view"], "observations")
        self.assertIn({"measure": "outputTokensPerSecond", "aggregation": "avg"}, queries[0]["metrics"])
        self.assertIn({"column": "type", "operator": "=", "value": "GENERATION", "type": "string"},
                      queries[0]["filters"])
        self.assertIn({"column": "sessionId", "operator": "=", "value": "session-1", "type": "string"},
                      queries[0]["filters"])
        self.assertEqual([query["filters"][-1]["value"] for query in queries[1:]], [
            "answer_ttft_seconds", "shortcut_ttft_seconds",
            "decode_tokens_per_second", "decode_tokens_per_second_avg",
            "answer_decode_tokens_per_second", "ttft_status", "tps_status",
        ])
        self.assertEqual(queries[-1]["view"], "scores-categorical")
        self.assertEqual(report["generation"], [{"value": 123}])
        self.assertEqual(report["units"]["generation_timeToFirstToken"], "milliseconds")
        self.assertEqual(report["units"]["generation_outputTokensPerSecond"], "tokens/second")
        self.assertEqual(report["units"]["decode_tokens_per_second"], "tokens/second")


class ThroughputTests(unittest.TestCase):
    def test_ollama_uses_server_eval_duration_for_streamed_and_buffered_calls(self):
        request = RequestTTFT(ts(100), "http_request", measurement_streaming=False)
        obs = Observation("gen-ollama-buf")
        gen = GenerationMeasurement(obs, "tool selection and answer", ts(100), request)
        request.generations.append(gen)
        with patch("app.ttft.timestamp", return_value=ts(105)):
            gen.finish({
                "message": {"content": "Hello world", "tool_calls": []},
                "eval_count": 100,
                "eval_duration": 2_000_000_000,  # 2.0s -> 50.0 tok/s
            })
        self.assertEqual(gen.decode_status, "measured")
        self.assertEqual(gen.decode_source, "provider_eval_duration")
        self.assertEqual(gen.decode_tokens_per_second, 50.0)
        self.assertEqual(gen.effective_output_tokens_per_second, 20.0)
        self.assertEqual(obs.metadata["generation_decode_tokens_per_second"], 50.0)
        summary = request.finalize("Hello world")
        self.assertEqual(summary["ttft_status"], "buffered")
        self.assertEqual(summary["tps_status"], "measured")
        self.assertEqual(summary["decode_tokens_per_second"], 50.0)
        self.assertEqual(summary["decode_tokens_per_second_avg"], 50.0)
        self.assertEqual(summary["answer_decode_tokens_per_second"], 50.0)

    def test_openai_responses_subtracts_reasoning_tokens_for_visible_decode(self):
        request = RequestTTFT(ts(100), "experiment_task", measurement_streaming=True)
        obs = Observation("gen-oai-resp")
        gen = GenerationMeasurement(obs, "tool selection and answer", ts(100), request)
        request.generations.append(gen)
        with patch("app.ttft.timestamp", return_value=ts(106)):
            gen.on_content("Visible answer", streamed=True)
        with patch("app.ttft.timestamp", return_value=ts(108)):
            gen.finish({
                "message": {"content": "Visible answer", "tool_calls": []},
                "provider_usage": {
                    "provider": "openai", "model": "gpt-test",
                    "prompt_tokens": 200, "completion_tokens": 560, "total_tokens": 760,
                    "cached_prompt_tokens": 0, "reasoning_tokens": 500,
                },
            })
        # Visible tokens = 560 - 500 = 60 over 2.0s -> 30.0 tok/s (not 280.0 tok/s!)
        self.assertEqual(gen.decode_status, "measured")
        self.assertEqual(gen.decode_source, "client_stream_visible")
        self.assertEqual(gen.decode_tokens_per_second, 30.0)
        # End-to-end companion = 560 / 8.0s -> 70.0 tok/s
        self.assertEqual(gen.effective_output_tokens_per_second, 70.0)

    def test_openai_buffered_keeps_decode_tps_unavailable_with_companion_effective_rate(self):
        request = RequestTTFT(ts(100), "http_request", measurement_streaming=False)
        obs = Observation("gen-oai-buf")
        gen = GenerationMeasurement(obs, "tool selection and answer", ts(100), request)
        request.generations.append(gen)
        with patch("app.ttft.timestamp", return_value=ts(104)):
            gen.finish({
                "message": {"content": "Buffered reply", "tool_calls": []},
                "provider_usage": {
                    "provider": "openai", "model": "gpt-6-luna",
                    "prompt_tokens": 100, "completion_tokens": 80, "total_tokens": 180,
                    "cached_prompt_tokens": 0, "reasoning_tokens": 0,
                },
            })
        self.assertEqual(gen.decode_status, "buffered")
        self.assertIsNone(gen.decode_tokens_per_second)
        self.assertEqual(gen.effective_output_tokens_per_second, 20.0)
        summary = request.finalize("Buffered reply")
        self.assertEqual(summary["tps_status"], "buffered")
        self.assertIsNone(summary["decode_tokens_per_second"])
        self.assertEqual(summary["effective_output_tokens_per_second"], 20.0)
        scores = experiment_throughput_evaluator(output=summary)
        self.assertEqual(len(scores), 1)
        self.assertEqual(scores[0]["name"], "tps_status")
        self.assertEqual(scores[0]["value"], "buffered")

    def test_openai_streamed_tool_turn_records_first_output_without_setting_ttft(self):
        sse = [
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"semantic_search","arguments":"{\\"q\\":\\"x\\"}"}}]}}]}',
            "",
            'data: {"choices":[],"usage":{"prompt_tokens":50,"completion_tokens":40,"total_tokens":90}}',
            "",
            "data: [DONE]",
            "",
        ]
        response = Response(sse, headers={"content-type": "text/event-stream"})
        settings = AgentSettings(provider="openai", model="gpt-6-luna", reasoning_effort="none")
        request = RequestTTFT(ts(100), "experiment_task", measurement_streaming=True)
        obs = Observation("gen-tool")
        gen = GenerationMeasurement(obs, "tool selection and answer", ts(100), request)
        request.generations.append(gen)
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}), \
             patch("app.models.agent.requests.post", return_value=response), \
             patch("app.ttft.timestamp", side_effect=[ts(101), ts(102)]):
            reply = _agent_chat(
                [{"role": "user", "content": "Q"}], None, settings,
                on_content=gen.on_content, on_output_delta=gen.on_output_delta,
                stream_for_measurement=True,
            )
            gen.finish(reply)
        self.assertIsNone(gen.first_content)
        self.assertIsNone(gen.ttft_seconds)
        self.assertEqual(gen.decode_status, "measured")
        self.assertEqual(gen.decode_source, "client_stream")
        self.assertEqual(gen.decode_tokens_per_second, 40.0)

    def test_multi_turn_weighted_average_and_final_answer_tps_and_run_evaluator(self):
        request = RequestTTFT(ts(100), "experiment_task", measurement_streaming=True)
        # Turn 1 (tool call): 20 tokens in 1.0s -> 20 tok/s
        g1 = GenerationMeasurement(Observation("g1"), "tool selection and answer", ts(100), request)
        request.generations.append(g1)
        with patch("app.ttft.timestamp", return_value=ts(101.5)):
            g1.finish({"message": {"content": "", "tool_calls": [{"function": {"name": "s"}}]},
                       "eval_count": 20, "eval_duration": 1_000_000_000})
        # Turn 2 (final answer): 180 tokens in 3.0s -> 60 tok/s
        g2 = GenerationMeasurement(Observation("g2"), "tool selection and answer", ts(102), request)
        request.generations.append(g2)
        with patch("app.ttft.timestamp", return_value=ts(102.5)):
            g2.on_content("Final answer", streamed=True)
        with patch("app.ttft.timestamp", return_value=ts(105.5)):
            g2.finish({"message": {"content": "Final answer", "tool_calls": []},
                       "eval_count": 180, "eval_duration": 3_000_000_000})

        result = {"answer": "Final answer", "agent_stopped": "content"}
        client = SimpleNamespace(update_current_span=Mock())
        finalize_experiment_result(result, request, client)
        # Token-weighted: (20 + 180) / (1 + 3) = 50.0 tok/s; simple avg: (20 + 60) / 2 = 40.0 tok/s; final answer: 60.0 tok/s
        self.assertEqual(result["decode_tokens_per_second"], 50.0)
        self.assertEqual(result["decode_tokens_per_second_avg"], 40.0)
        self.assertEqual(result["answer_decode_tokens_per_second"], 60.0)
        # Packed into the single ttft_json span attribute (0 extra OTel attributes)
        span_meta = client.update_current_span.call_args.kwargs["metadata"]
        self.assertEqual(list(span_meta.keys()), ["ttft_json"])
        packed = json.loads(span_meta["ttft_json"])
        self.assertEqual(float(packed["decode_tokens_per_second"]), 50.0)
        self.assertEqual(float(packed["answer_decode_tokens_per_second"]), 60.0)

        item_scores = {s["name"]: s for s in experiment_throughput_evaluator(output=result)}
        self.assertEqual(item_scores["decode_tokens_per_second"]["value"], 50.0)
        self.assertEqual(item_scores["decode_tokens_per_second_avg"]["value"], 40.0)
        self.assertEqual(item_scores["answer_decode_tokens_per_second"]["value"], 60.0)

        shortcut_row = mark_replay_result({"answer": "old", "decode_tokens_per_second": 99.0})
        self.assertIsNone(shortcut_row["decode_tokens_per_second"])
        self.assertEqual(shortcut_row["tps_status"], "not_applicable_replay")

        run_summary = summarize_throughput([{"output": result}, {"output": shortcut_row}])
        self.assertEqual(run_summary["all_turns"]["count"], 1)
        self.assertEqual(run_summary["all_turns"]["weighted_tps"], 50.0)
        self.assertEqual(run_summary["all_turns"]["avg_turn_mean_tps"], 40.0)
        self.assertEqual(run_summary["answer"]["mean_tps"], 60.0)

        run_scores = {s["name"]: s for s in experiment_throughput_run_evaluator(
            item_results=[SimpleNamespace(output=result), SimpleNamespace(output=shortcut_row)]
        )}
        self.assertEqual(run_scores["tps_decode_weighted"]["value"], 50.0)
        self.assertEqual(run_scores["tps_decode_avg_turn_mean"]["value"], 40.0)
        self.assertEqual(run_scores["tps_answer_mean"]["value"], 60.0)
        self.assertEqual(run_scores["tps_measured_count"]["value"], 1)

    def test_local_generate_records_decode_tps_in_generation_metadata(self):
        from app.models.local import local_generate
        obs = Observation("local-gen")
        fake_response = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "message": {"content": "rewritten query"},
                "prompt_eval_count": 30, "eval_count": 15, "eval_duration": 300_000_000,
            },
        )
        with patch("app.models.local.requests.post", return_value=fake_response), \
             patch("app.models.local._observe", side_effect=lambda *a, **k: nullcontext(obs)):
            out = local_generate([{"role": "user", "content": "q"}], "qwen3:8b", (64,))
        self.assertEqual(out, "rewritten query")
        self.assertEqual(obs.metadata["generation_decode_tokens_per_second"], 50.0)
        self.assertEqual(obs.metadata["decode_tps_status"], "measured")


if __name__ == "__main__":
    unittest.main()
