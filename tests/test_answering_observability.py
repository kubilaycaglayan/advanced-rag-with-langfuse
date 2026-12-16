"""The resolved answering adapter carries index telemetry completeness to experiment output."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.answering.execution import execute_question


class AnsweringObservabilityTests(unittest.TestCase):
    def test_result_preserves_metrics_completeness_errors(self):
        agent = {
            "answer": "Answer.", "evidence": [], "citations": [], "passage_ids": [],
            "trace": [], "usage": {}, "tool_calls": 0, "stopped": "content",
            "latency_seconds": 0.1, "index_access_events": [], "qdrant_requests": [],
            "metrics_completeness_errors": ["Index access batch telemetry failed: RuntimeError"],
        }
        resolved = SimpleNamespace(
            corpus_id="millennium", config=SimpleNamespace(query_transformation_model=SimpleNamespace(name="model")),
            agent_settings=SimpleNamespace(provider="openai", model="model"), version="v-test",
            version_fields={},
        )
        with patch("app.answering.execution.run_graph_agent", return_value=agent):
            result = execute_question("Question?", resolved, "passages")
        self.assertEqual(result["metrics_completeness_errors"], agent["metrics_completeness_errors"])
        self.assertEqual(result["query_transformation_model"], "model")
        self.assertEqual(result["agent_model"], "model")


if __name__ == "__main__":
    unittest.main()
