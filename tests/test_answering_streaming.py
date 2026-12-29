import io
import json
import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

import requests

from app.agent.state import AgentSettings, AgentState
from app.answering.execution import execute_question
from app.answering.streaming import AnswerStream, answer_stream, current_answer_stream
from app.models.agent import _agent_chat, _tracked_agent_chat
from app.pipelines.config import ResolvedPipelineConfig


class FakeResponse:
    def __init__(self, lines=(), payload=None, *, ok=True, status_code=200):
        self.lines = list(lines)
        self.payload = payload or {}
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


class NonStreamResponse:
    def __init__(self, payload, *, ok=True, status_code=200):
        self.payload = payload
        self.ok = ok
        self.status_code = status_code

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload

    def close(self):
        return None


def sse_lines(*events, ensure_ascii=True):
    lines = []
    for event in events:
        if event == "[DONE]":
            lines.extend(("data: [DONE]", ""))
        else:
            lines.extend((f"data: {json.dumps(event, ensure_ascii=ensure_ascii)}", ""))
    return lines


def real_stream_response(lines, *, content_type="text/event-stream"):
    body = "".join(f"{line}\n" for line in lines).encode("utf-8")
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = content_type
    response.encoding = requests.utils.get_encoding_from_headers(response.headers)
    response.raw = io.BytesIO(body)
    return response


class AnswerStreamTests(unittest.TestCase):
    def test_buffered_finish_uses_an_ordinary_token(self):
        events = []
        stream = AnswerStream(events.append)
        stream.finish("Hello world")
        self.assertEqual(events, [{"type": "token", "text": "Hello world"}])
        stream.token("late")
        self.assertEqual(len(events), 1)

    def test_revised_candidate_is_replaced_not_appended(self):
        events = []
        stream = AnswerStream(events.append)
        stream.token("draft")
        stream.start_candidate()
        stream.token("final")
        stream.finish("final [E1]")
        self.assertEqual(events, [
            {"type": "token", "text": "draft"},
            {"type": "answer_replace", "text": ""},
            {"type": "token", "text": "final"},
            {"type": "answer_replace", "text": "final [E1]"},
        ])


class ProviderStreamingTests(unittest.TestCase):
    def test_ollama_streams_deltas_and_preserves_usage(self):
        response = FakeResponse([
            json.dumps({"message": {"content": "Hello "}}),
            json.dumps({"message": {"content": "world"}}),
            json.dumps({"done": True, "prompt_eval_count": 10, "eval_count": 2}),
        ])
        settings = AgentSettings(provider="ollama", model="test", streaming_tool_pipeline=False)
        tokens = []
        with patch("app.models.agent.requests.post", return_value=response) as post:
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual(tokens, ["Hello ", "world"])
        self.assertEqual(result["message"]["content"], "Hello world")
        self.assertEqual(result["prompt_eval_count"], 10)
        self.assertEqual(result["eval_count"], 2)
        self.assertTrue(post.call_args.kwargs["json"]["stream"])
        self.assertTrue(post.call_args.kwargs["stream"])
        self.assertTrue(response.closed)

    def test_tool_bearing_ollama_call_keeps_non_streaming_fallback_when_disabled(self):
        response = NonStreamResponse({"message": {"content": "Buffered", "tool_calls": []}})
        settings = AgentSettings(provider="ollama", model="test", streaming_tool_pipeline=False)
        tokens = []
        with patch("app.models.agent.requests.post", return_value=response) as post:
            result = _agent_chat([{"role": "user", "content": "Q"}], [{"type": "function"}],
                                 settings, on_token=tokens.append)
        self.assertEqual(tokens, ["Buffered"])
        self.assertEqual(result["message"]["content"], "Buffered")
        self.assertFalse(post.call_args.kwargs["json"]["stream"])

    def test_ollama_retries_non_streaming_only_before_output(self):
        calls = []

        def post(_url, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                raise requests.exceptions.ConnectionError("offline")
            return NonStreamResponse({"message": {"content": "Buffered", "tool_calls": []},
                                      "prompt_eval_count": 3, "eval_count": 1})

        settings = AgentSettings(provider="ollama", model="test")
        tokens = []
        with patch("app.models.agent.requests.post", side_effect=post):
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual(tokens, ["Buffered"])
        self.assertEqual(result["message"]["content"], "Buffered")
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0]["json"]["stream"])
        self.assertFalse(calls[1]["json"]["stream"])

    def test_ollama_does_not_retry_after_partial_output(self):
        class BrokenResponse(FakeResponse):
            def iter_lines(self, decode_unicode=False):
                yield json.dumps({"message": {"content": "partial"}})
                raise requests.exceptions.ChunkedEncodingError("broken")

        settings = AgentSettings(provider="ollama", model="test")
        tokens = []
        with patch("app.models.agent.requests.post", return_value=BrokenResponse()) as post:
            with self.assertRaises(requests.exceptions.ChunkedEncodingError):
                _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual(tokens, ["partial"])
        self.assertEqual(post.call_count, 1)

    def test_openai_chat_stream_normalizes_content_tool_calls_and_usage(self):
        events = [
            {"choices": [{"delta": {"content": "Hello "}}]},
            {"choices": [{"delta": {"content": "world"}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call-1", "function": {
                "name": "semantic_search", "arguments": '{"query":'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {
                "arguments": '"report"}'}}]}}]},
            {"choices": [], "usage": {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11}},
            "[DONE]",
        ]
        response = FakeResponse(sse_lines(*events))
        settings = AgentSettings(provider="openai", model="gpt-6-luna", reasoning_effort="none")
        tokens = []
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only"}), \
             patch("app.models.agent.requests.post", return_value=response) as post:
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual(tokens, ["Hello ", "world"])
        self.assertEqual(result["message"]["content"], "Hello world")
        self.assertEqual(result["message"]["tool_calls"][0]["function"]["arguments"], {"query": "report"})
        self.assertEqual(result["eval_count"], 3)
        self.assertTrue(post.call_args.kwargs["json"]["stream"])
        self.assertEqual(post.call_args.kwargs["json"]["stream_options"], {"include_usage": True})

    def test_openai_responses_stream_uses_completed_response_and_usage(self):
        completed = {
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "Hello world"}]}],
            "usage": {"input_tokens": 4, "output_tokens": 2, "total_tokens": 6,
                      "input_tokens_details": {"cached_tokens": 1},
                      "output_tokens_details": {"reasoning_tokens": 0}},
        }
        response = FakeResponse(sse_lines(
            {"type": "response.output_text.delta", "delta": "Hello "},
            {"type": "response.output_text.delta", "delta": "world"},
            {"type": "response.completed", "response": completed},
            "[DONE]",
        ))
        settings = AgentSettings(provider="openai", model="gpt-6-luna", reasoning_effort="high")
        tokens = []
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only"}), \
             patch("app.models.agent.requests.post", return_value=response):
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual(tokens, ["Hello ", "world"])
        self.assertEqual(result["message"]["content"], "Hello world")
        self.assertEqual(result["prompt_eval_count"], 4)
        self.assertEqual(result["eval_count"], 2)
        self.assertEqual(result["provider_usage"]["cached_prompt_tokens"], 1)

    def test_openai_streamless_response_falls_back_without_losing_answer(self):
        payload = {"choices": [{"message": {"content": "Buffered", "tool_calls": []}}],
                   "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}}
        responses = [NonStreamResponse(payload), NonStreamResponse(payload)]
        settings = AgentSettings(provider="openai", model="gpt-6-luna", reasoning_effort="none")
        tokens = []
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only"}), \
             patch("app.models.agent.requests.post", side_effect=responses) as post:
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual(tokens, ["Buffered"])
        self.assertEqual(result["message"]["content"], "Buffered")
        self.assertEqual(post.call_count, 2)
        self.assertTrue(post.call_args_list[0].kwargs["json"]["stream"])
        self.assertNotIn("stream", post.call_args_list[1].kwargs["json"])

    def test_openai_responses_stream_decodes_utf8_sse_without_charset_header(self):
        text = "Mikael Blomkvist’s office is on Götgatan — “Millennium”."
        completed = {
            "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
            "usage": {"input_tokens": 4, "output_tokens": 8, "total_tokens": 12},
        }
        response = real_stream_response(
            sse_lines(
                {"type": "response.output_text.delta", "delta": "Mikael Blomkvist’s "},
                {"type": "response.output_text.delta", "delta": "office is on Götgatan — “Millennium”."},
                {"type": "response.completed", "response": completed},
                "[DONE]",
                ensure_ascii=False,
            ),
            content_type="text/event-stream",
        )
        settings = AgentSettings(provider="openai", model="gpt-6.2-sol", reasoning_effort="low")
        tokens = []
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only"}), \
             patch("app.models.agent.requests.post", return_value=response):
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual("".join(tokens), text)
        self.assertEqual(result["message"]["content"], text)

    def test_openai_chat_stream_decodes_utf8_sse_without_charset_header(self):
        text = "Lisbeth Salander’s sister is Camilla — “Götgatan”."
        response = real_stream_response(
            sse_lines(
                {"choices": [{"delta": {"content": "Lisbeth Salander’s "}}]},
                {"choices": [{"delta": {"content": "sister is Camilla — “Götgatan”."}}]},
                {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 9, "total_tokens": 14}},
                "[DONE]",
                ensure_ascii=False,
            ),
            content_type="text/event-stream",
        )
        settings = AgentSettings(provider="openai", model="gpt-6-luna", reasoning_effort="none")
        tokens = []
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only"}), \
             patch("app.models.agent.requests.post", return_value=response):
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual("".join(tokens), text)
        self.assertEqual(result["message"]["content"], text)

    def test_ollama_stream_decodes_utf8_even_without_charset_header(self):
        text = "Blomkvist’s office on Götgatan."
        response = real_stream_response(
            [
                json.dumps({"message": {"content": "Blomkvist’s "}}, ensure_ascii=False),
                json.dumps({"message": {"content": "office on Götgatan."}}, ensure_ascii=False),
                json.dumps({"done": True, "prompt_eval_count": 4, "eval_count": 5}),
            ],
            content_type="text/plain",
        )
        settings = AgentSettings(provider="ollama", model="test", streaming_tool_pipeline=False)
        tokens = []
        with patch("app.models.agent.requests.post", return_value=response):
            result = _agent_chat([{"role": "user", "content": "Q"}], None, settings, on_token=tokens.append)
        self.assertEqual("".join(tokens), text)
        self.assertEqual(result["message"]["content"], text)


class AgentStreamingIntegrationTests(unittest.TestCase):
    def test_tracked_chat_forwards_only_answer_producing_calls(self):
        state = AgentState(question="Q", collection="fixture", config=ResolvedPipelineConfig(),
                           settings=AgentSettings(provider="ollama", model="test"), started=0.0)
        events = []
        with answer_stream(events.append), \
             patch("app.models.agent._agent_chat") as chat, \
             patch("app.models.agent.observation", return_value=nullcontext(None)), \
             patch("app.models.agent.update_observation"), \
             patch("app.models.agent.record_request"):
            def reply(messages, tools, settings, **kwargs):
                if kwargs.get("on_token"):
                    kwargs["on_token"]("Hello ")
                    kwargs["on_token"]("world")
                return {"message": {"content": "Hello world", "tool_calls": []},
                        "prompt_eval_count": 2, "eval_count": 2}

            chat.side_effect = reply
            _tracked_agent_chat(state, [{"role": "user", "content": "Q"}], None, "forced answer")
            _tracked_agent_chat(state, [{"role": "user", "content": "Q"}], None, "submission verification")
            current_answer_stream().finish("Hello world")

        self.assertEqual(events, [{"type": "token", "text": "Hello "}, {"type": "token", "text": "world"}])
        self.assertNotIn("on_token", chat.call_args_list[1].kwargs)

    def test_execute_question_uses_live_stream_instead_of_word_replay(self):
        resolved = SimpleNamespace(corpus_id="other", version="test", agent_settings=AgentSettings(provider="ollama", model="test"),
                                   config=ResolvedPipelineConfig(), version_fields={})
        events = []

        def agent(*args, **kwargs):
            stream = current_answer_stream()
            stream.start_candidate()
            stream.token("Hello ")
            return {"answer": "Hello [E1]", "evidence": [], "trace": [], "latency_seconds": 1.0}

        with answer_stream(events.append), \
             patch("app.answering.execution.run_graph_agent", side_effect=agent), \
             patch("app.answering.execution.agent_prompt", return_value="system"), \
             patch("app.answering.execution.time.sleep", side_effect=AssertionError("replay sleep used")):
            result = execute_question("Q", resolved, "fixture", on_token=lambda text: None)

        self.assertEqual(result["answer"], "Hello [E1]")
        self.assertEqual(events, [{"type": "token", "text": "Hello "},
                                  {"type": "answer_replace", "text": "Hello [E1]"}])


if __name__ == "__main__":
    unittest.main()
