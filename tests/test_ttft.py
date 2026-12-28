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
    GenerationMeasurement, RequestTTFT, Timestamp, experiment_ttft_evaluator,
    experiment_ttft_run_evaluator, finalize_experiment_result, mark_replay_result, mark_shortcut,
    score_current_result,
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
    def __init__(self, lines=(), payload=None):
        self.lines = list(lines)
        self.payload = payload or {}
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
        score = client.score_current_span.call_args.kwargs
        self.assertEqual(score["name"], "ttft_status")
        self.assertEqual(score["data_type"], "CATEGORICAL")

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
        client.score_current_span.assert_called_once()
        score = client.score_current_span.call_args.kwargs
        self.assertEqual(score["name"], "answer_ttft_seconds")
        self.assertEqual(score["data_type"], "NUMERIC")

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
        self.assertEqual(client.score_current_span.call_args.kwargs["name"], "ttft_status")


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
        self.assertEqual(len(queries), 4)
        self.assertEqual(queries[0]["view"], "observations")
        self.assertIn({"column": "type", "operator": "=", "value": "GENERATION", "type": "string"},
                      queries[0]["filters"])
        self.assertIn({"column": "sessionId", "operator": "=", "value": "session-1", "type": "string"},
                      queries[0]["filters"])
        self.assertEqual([query["filters"][-1]["value"] for query in queries[1:]],
                         ["answer_ttft_seconds", "shortcut_ttft_seconds", "ttft_status"])
        self.assertEqual(queries[-1]["view"], "scores-categorical")
        self.assertEqual(report["generation"], [{"value": 123}])
        self.assertEqual(report["units"]["generation_timeToFirstToken"], "milliseconds")


if __name__ == "__main__":
    unittest.main()
