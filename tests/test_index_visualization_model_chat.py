import importlib.util
from pathlib import Path
from unittest import TestCase


SERVER_PATH = Path(__file__).parents[1] / "frontends" / "index-visualization" / "server.py"
SPEC = importlib.util.spec_from_file_location("index_visualization_server", SERVER_PATH)
SERVER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SERVER)


class ModelChatRegistryTests(TestCase):
    def test_parse_chat_models_preserves_tags_with_colons(self):
        models = SERVER.parse_chat_models(["candidate=Candidate=qwen3:8b"])
        self.assertEqual(models, [{"id": "candidate", "label": "Candidate", "model": "qwen3:8b"}])

    def test_parse_chat_models_rejects_invalid_specs(self):
        with self.assertRaises(ValueError):
            SERVER.parse_chat_models(["candidate=qwen3:8b"])

