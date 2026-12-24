"""Full payload tracing must preserve provider behavior and durable snapshots."""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from app.models import agent
from scripts.distillation.provider_trace import full_provider_traces


class ProviderTrace(unittest.TestCase):
    def test_preserves_request_response_and_untruncated_snapshots(self):
        payload = {"model": "test", "messages": [{"role": "user", "content": "question"}],
                   "tools": [{"type": "function", "function": {"name": "search"}}]}
        reply = {"message": {"content": "long response " * 500}, "eval_count": 1500}
        captured = {}
        settings = SimpleNamespace(provider="ollama", model="test")

        @contextmanager
        def span(*args, **kwargs):
            yield captured

        def update(handle, **fields):
            handle.update(fields)

        def chat(messages, tools, selected_settings, **kwargs):
            self.assertIs(messages, payload["messages"])
            self.assertIs(tools, payload["tools"])
            self.assertIs(selected_settings, settings)
            agent.record_request(payload, messages, settings, "ollama")
            return reply

        with (patch.object(agent, "_agent_chat", chat), patch.object(agent, "record_request") as original_record,
              patch("scripts.distillation.provider_trace.observation", span),
              patch("scripts.distillation.provider_trace.update", update)):
            with full_provider_traces():
                result = agent._agent_chat(payload["messages"], payload["tools"], settings, compact=True)
            self.assertIs(result, reply)
            original_record.assert_called_once_with(payload, payload["messages"], settings, "ollama")
            self.assertIs(agent._agent_chat, chat)
        self.assertEqual(captured["input"], payload)
        self.assertEqual(captured["output"], reply)
        reply["message"]["content"] = "mutated later"
        payload["messages"][0]["content"] = "mutated later"
        self.assertGreater(len(captured["output"]["message"]["content"]), 2000)
        self.assertEqual(captured["input"]["messages"][0]["content"], "question")

    def test_provider_errors_propagate_and_patches_are_restored(self):
        @contextmanager
        def span(*args, **kwargs):
            yield None

        def chat(*args, **kwargs):
            raise RuntimeError("provider unavailable")

        with patch.object(agent, "_agent_chat", chat), patch("scripts.distillation.provider_trace.observation", span):
            with self.assertRaisesRegex(RuntimeError, "provider unavailable"), full_provider_traces():
                agent._agent_chat([], [], None)
            self.assertIs(agent._agent_chat, chat)
