"""Tests for visitor-presence Ollama keep-alive and /warm endpoint."""
from __future__ import annotations

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.agent.state import AgentSettings
from app.api.application import app
from app.models import keep_alive
from app.models.agent import _ollama_chat


class KeepAliveParsingTests(TestCase):
    def test_parse_keep_alive_supports_ints_and_durations(self):
        self.assertIsNone(keep_alive.parse_keep_alive(None))
        self.assertIsNone(keep_alive.parse_keep_alive("   "))
        self.assertEqual(keep_alive.parse_keep_alive("-1"), -1)
        self.assertEqual(keep_alive.parse_keep_alive("0"), 0)
        self.assertEqual(keep_alive.parse_keep_alive("180"), 180)
        self.assertEqual(keep_alive.parse_keep_alive(-1), -1)
        self.assertEqual(keep_alive.parse_keep_alive("3m"), "3m")
        self.assertEqual(keep_alive.parse_keep_alive("1h30m"), "1h30m")
        for bad in (True, "forever", "3d", "-3m"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                keep_alive.parse_keep_alive(bad)

    def test_ollama_chat_omits_keep_alive_by_default_and_includes_when_scoped(self):
        payloads: list[dict] = []

        def fake_post(_url, **kwargs):
            payloads.append(kwargs["json"])
            return SimpleNamespace(
                headers={"content-type": "application/json"},
                raise_for_status=lambda: None,
                json=lambda: {"message": {"content": "ok", "tool_calls": []}},
                close=lambda: None,
            )

        settings = AgentSettings(provider="ollama", model="local-test", context_length=16384)
        with patch("app.models.agent.requests.post", side_effect=fake_post), \
             patch.dict("os.environ", {"OLLAMA_URL": "http://example.invalid"}, clear=False):
            _ollama_chat([{"role": "user", "content": "hi"}], None, settings)
            with keep_alive.ollama_keep_alive("3m"):
                _ollama_chat([{"role": "user", "content": "hi"}], None, settings)

        self.assertNotIn("keep_alive", payloads[0])
        self.assertEqual(payloads[1]["keep_alive"], "3m")
        self.assertEqual(payloads[1]["options"]["num_ctx"], 16384)


class TriggerWarmTests(TestCase):
    def setUp(self):
        keep_alive.reset_warm_state()

    def tearDown(self):
        keep_alive.reset_warm_state()

    def _resolved(self, *, provider: str = "ollama", model: str = "test-model", ctx: int = 16384):
        return SimpleNamespace(
            agent_settings=AgentSettings(provider=provider, model=model, context_length=ctx),
            config=SimpleNamespace(
                onnx_retrieval_runtime=False,
                embedding_model=SimpleNamespace(name="emb", revision=None),
                reranker_model=SimpleNamespace(name="rerank", revision=None),
            ),
        )

    def test_disabled_when_flag_not_set(self):
        with patch.dict("os.environ", {"UI_KEEP_ALIVE_ENABLED": "false"}, clear=False):
            self.assertEqual(keep_alive.trigger_warm(async_run=False), {"status": "disabled"})

    def test_warms_ollama_with_exact_context_and_debounces_while_loaded(self):
        posts: list[dict] = []

        def fake_post(url, **kwargs):
            posts.append({"url": url, "json": kwargs["json"]})
            return SimpleNamespace(raise_for_status=lambda: None)

        ps_models = [{"name": "test-model", "context_length": 16384}]

        def fake_get(_url, **_kwargs):
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"models": ps_models})

        env = {
            "UI_KEEP_ALIVE_ENABLED": "true",
            "UI_OLLAMA_KEEP_ALIVE": "3m",
            "UI_WARM_MIN_INTERVAL_SECONDS": "60",
            "OLLAMA_URL": "http://example.invalid",
        }
        with patch.dict("os.environ", env, clear=False), \
             patch("app.pipelines.resolver.resolve", return_value=self._resolved()), \
             patch("app.experiments.queue.has_active_execution", return_value=False), \
             patch("app.api.access.is_ask_slot_busy", return_value=False), \
             patch("app.models.keep_alive._warm_retrieval_models") as warm_ret, \
             patch("app.models.keep_alive.requests.post", side_effect=fake_post), \
             patch("app.models.keep_alive.requests.get", side_effect=fake_get):
            first = keep_alive.trigger_warm("v2.51", async_run=False)
            self.assertEqual(first, {"status": "warm", "model": "test-model", "keep_alive": "3m"})
            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0]["url"], "http://example.invalid/api/chat")
            self.assertEqual(posts[0]["json"], {
                "model": "test-model",
                "messages": [],
                "keep_alive": "3m",
                "options": {"num_ctx": 16384},
            })
            warm_ret.assert_called_once()

            # Second call within debounce window while /api/ps confirms loaded -> no second /api/chat
            second = keep_alive.trigger_warm("v2.51", async_run=False)
            self.assertEqual(second, {"status": "warm", "model": "test-model"})
            self.assertEqual(len(posts), 1)

            # If model is unloaded externally, next call immediately re-warms even within debounce window
            ps_models.clear()
            third = keep_alive.trigger_warm("v2.51", async_run=False)
            self.assertEqual(third, {"status": "warm", "model": "test-model", "keep_alive": "3m"})
            self.assertEqual(len(posts), 2)

    def test_skips_when_experiment_active_or_ask_busy_or_openai(self):
        env = {"UI_KEEP_ALIVE_ENABLED": "true", "UI_OLLAMA_KEEP_ALIVE": "3m"}
        with patch.dict("os.environ", env, clear=False):
            with patch("app.experiments.queue.has_active_execution", return_value=True):
                self.assertEqual(keep_alive.trigger_warm(async_run=False),
                                 {"status": "skipped", "reason": "experiment_active"})
            with patch("app.experiments.queue.has_active_execution", return_value=False), \
                 patch("app.api.access.is_ask_slot_busy", return_value=True):
                self.assertEqual(keep_alive.trigger_warm(async_run=False), {"status": "busy"})
            with patch("app.experiments.queue.has_active_execution", return_value=False), \
                 patch("app.api.access.is_ask_slot_busy", return_value=False), \
                 patch("app.pipelines.resolver.resolve", return_value=self._resolved(provider="openai")):
                self.assertEqual(keep_alive.trigger_warm(async_run=False),
                                 {"status": "skipped", "reason": "non_ollama_provider"})

    def test_warm_http_endpoint_returns_202(self):
        client = TestClient(app)
        with patch("app.api.questions.trigger_warm", return_value={"status": "warming", "model": "m"}) as mocked:
            resp = client.post("/warm", json={"pipeline": "v2.51", "source": "frontend"})
        self.assertEqual(resp.status_code, 202)
        self.assertEqual(resp.json(), {"status": "warming", "model": "m"})
        mocked.assert_called_once_with("v2.51")

    def test_shared_ask_lock_path_coordinates_busy_check_and_slot_across_corpora(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from fastapi import HTTPException
        from app.api import access

        with TemporaryDirectory() as directory:
            shared_lock = Path(directory) / "interactive-ask.lock"
            with patch.dict("os.environ", {"INTERACTIVE_ASK_LOCK_PATH": str(shared_lock)}, clear=False):
                with patch("app.api.access.corpus_data_dir", return_value=Path(directory) / "millennium"):
                    self.assertFalse(access.is_ask_slot_busy())
                    slot = access._reserve_ask_slot()
                try:
                    with patch("app.api.access.corpus_data_dir", return_value=Path(directory) / "thealienist"):
                        self.assertTrue(access.is_ask_slot_busy())
                        with self.assertRaises(HTTPException) as ctx:
                            access._reserve_ask_slot()
                        self.assertEqual(ctx.exception.status_code, 429)
                finally:
                    slot.close()
                self.assertFalse(access.is_ask_slot_busy())
