"""Unit checks for the qm_ quality-metric extraction and precision scoring."""
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.evaluation.metrics import SearchCall, _context_text, _precision_at, _ollama_json, extract_trace, faithfulness_context, score_trace


class QualityMetricChecks(unittest.TestCase):
    def test_precision_at_k_uses_the_requested_cutoff(self):
        call = SearchCall(observation_id="obs", tool="tool: semantic_search", query="q",
                          hit_ids=["a", "b", "c", "d", "e"])
        self.assertEqual(_precision_at(call, {"a", "c", "x"}, 5), 0.4)
        self.assertIsNone(_precision_at(call, {"a", "c"}, 10))

    def test_extract_trace_keeps_ranked_hits_read_passages_and_answer(self):
        observations = [
            SimpleNamespace(id="search", name="tool: semantic_search", output=json.dumps({
                "query": "q", "hits": [{"id": "11111111", "text": "one"},
                                        {"id": "22222222", "text": "two"}]})),
            SimpleNamespace(id="read", name="tool: read_passage", output=json.dumps({
                "passage": {"id": "33333333", "text": "three"},
                "neighbours": [{"id": "44444444", "text": "four"}]})),
            SimpleNamespace(id="root", name="experiment-item-task", output=json.dumps({
                "answer": "Yes.", "evidence": [{"id": "55555555", "text": "five"}]})),
        ]
        calls, union_ids, texts, answer, locations = extract_trace(observations)
        self.assertEqual(answer, "Yes.")
        self.assertEqual([call.hit_ids for call in calls], [["11111111", "22222222"]])
        self.assertEqual(union_ids, {"11111111", "22222222", "33333333", "44444444", "55555555"})
        self.assertEqual(texts["44444444"], "four")

    def test_extract_trace_reads_cached_passage_search_lists(self):
        observations = [
            SimpleNamespace(id="dense", name="cache bypassed: search",
                            input={"query": "dense", "limit": 30},
                            output=[{"id": "aaaaaaaa-1111", "payload": {"text": "dense hit", "book": "Book"}}]),
            SimpleNamespace(id="toolish", name="cache refreshed: search",
                            input={"query": "ranked", "limit": 5},
                            output=[{"id": f"{index:08d}-xxxx", "text": f"hit {index}"} for index in range(5)]),
            SimpleNamespace(id="scene", name="cache hit: search",
                            input={"query": "scene", "limit": 30},
                            output=[{"id": "scene-1", "payload": {"members": ["bbbbbbbb-2222"], "summary": "scene"}}]),
            SimpleNamespace(id="scene-tool", name="cache hit: search",
                            input={"query": "scene-tool", "limit": 5},
                            output=[{"id": "scene-2", "payload": {"members": ["cccccccc-3333"], "summary": "scene"}}]),
        ]
        calls, union_ids, texts, _, _ = extract_trace(observations)
        self.assertEqual([call.query for call in calls], ["ranked"])
        self.assertEqual(calls[0].hit_ids, ["00000000", "00000001", "00000002", "00000003", "00000004"])
        self.assertEqual(union_ids, {"00000000", "00000001", "00000002", "00000003", "00000004", "cccccccc"})
        self.assertNotIn("aaaaaaaa", union_ids)
        self.assertNotIn("bbbbbbbb", union_ids)
        self.assertNotIn("aaaaaaaa", texts)

    def test_extract_trace_prefers_tool_search_calls_over_duplicate_cache_lists(self):
        observations = [
            SimpleNamespace(id="tool", name="tool: keyword_search",
                            output={"query": "ranked", "hits": [{"id": "11111111"}, {"id": "22222222"},
                                                                {"id": "33333333"}, {"id": "44444444"},
                                                                {"id": "55555555"}]}),
            SimpleNamespace(id="cache", name="cache bypassed: search",
                            input={"query": "ranked", "limit": 5},
                            output=[{"id": "11111111"}, {"id": "22222222"}, {"id": "33333333"},
                                    {"id": "44444444"}, {"id": "55555555"}]),
        ]
        calls, union_ids, _, _, _ = extract_trace(observations)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].tool, "tool: keyword_search")
        self.assertIn("11111111", union_ids)


    def test_extract_trace_prefers_full_read_text_over_a_search_snippet(self):
        observations = [
            SimpleNamespace(id="search", name="tool: semantic_search", output=json.dumps({
                "query": "q", "hits": [{"id": "11111111", "text": "short snippet"}]})),
            SimpleNamespace(id="read", name="tool: read_passage", output=json.dumps({
                "passage": {"id": "11111111", "text": "the full passage text"},
                "neighbours": []})),
        ]
        _, _, texts, _, _ = extract_trace(observations)
        self.assertEqual(texts["11111111"], "the full passage text")

    def test_faithfulness_uses_recorded_model_input_not_trace_evidence(self):
        root = SimpleNamespace(name="agent run", output={"stopped": "submit"})
        generation = SimpleNamespace(name="query agent model: tool selection and answer", start_time=1,
                                     input=json.dumps([{"role": "tool", "content": "actual snippet"}]))
        extra = SimpleNamespace(name="tool: read_passage", output={"passage": {"text": "unseen text"}})
        self.assertEqual(faithfulness_context([root, generation, extra]), ("actual snippet", None))

    def test_faithfulness_accepts_long_context_but_rejects_rewritten_context(self):
        root = SimpleNamespace(name="agent run", output={"stopped": "submit"})
        generation = SimpleNamespace(name="query agent model: tool selection and answer", start_time=1,
                                     input=[{"role": "tool", "content": "x" * 12001}])
        self.assertEqual(faithfulness_context([root, generation])[0], "x" * 12001)
        self.assertIsNone(faithfulness_context([root, generation, SimpleNamespace(name="coverage rewrite")])[0])

    def test_budget_answer_uses_recorded_final_handoff_context(self):
        observations = [
            SimpleNamespace(name="agent run", output={"stopped": "budget"}),
            SimpleNamespace(name="query agent model: tool selection and answer", start_time=1,
                            input=[{"role": "tool", "content": "older context"}]),
            SimpleNamespace(name="query agent model: forced answer", start_time=2,
                            input=[{"role": "tool", "content": "final handoff context"}]),
        ]
        self.assertEqual(faithfulness_context(observations), ("final handoff context", None))
        self.assertIsNone(faithfulness_context(observations[:2])[0])

    @patch("app.evaluation.metrics.requests.post")
    def test_judge_expands_context_for_long_inputs_and_rejects_oversize(self, post):
        post.return_value.json.return_value = {"message": {"content": "{}"}}
        _ollama_json([{"role": "user", "content": "x" * 35000}], {}, "judge")
        self.assertEqual(post.call_args.kwargs["json"]["options"]["num_ctx"], 65536)
        with self.assertRaisesRegex(ValueError, "maximum safe context"):
            _ollama_json([{"role": "user", "content": "x" * 262144}], {}, "judge")

    def test_context_text_marks_each_passage_with_its_id(self):
        text = _context_text({"a", "b"}, {"a": "first", "b": "second"})
        self.assertEqual(text, "[a] first\n\n[b] second")

    def test_scores_are_attached_to_timed_child_observations(self):
        client = MagicMock()
        stack = []
        spans = {}

        @contextmanager
        def start(*, name, **kwargs):
            span = MagicMock()
            spans[name] = (span, stack[-1] if stack else None)
            stack.append(name)
            try:
                yield span
            finally:
                stack.pop()

        client.start_as_current_observation.side_effect = start
        observations = [
            SimpleNamespace(id="root", name="experiment-item-run", parent_observation_id=None, output={}),
            SimpleNamespace(id="search", name="tool: semantic_search", parent_observation_id="root",
                            output={"hits": [{"id": "12345678"}]}),
            SimpleNamespace(name="agent run", output={"stopped": "submit", "answer": "answer"}),
            SimpleNamespace(name="query agent model: tool selection and answer", start_time=1,
                            input=[{"role": "tool", "content": "evidence"}], output={}),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "qrels.json"
            path.write_text(json.dumps({"version": 4, "index_collection": "idx", "datasets": {
                "set": {"item": {"question": "question", "passages": [
                    {"short_id": "12345678", "relevance": "direct"}]}}}}))
            with patch("app.evaluation.metrics.Langfuse", return_value=client), \
                 patch("app.evaluation.metrics.fetch_observations", return_value=observations), \
                 patch("app.evaluation.metrics.judge_faithfulness", return_value={"score": 1.0}), \
                 patch("app.evaluation.metrics.judge_relevancy", return_value={"score": 0.8}):
                result = score_trace("trace", path, "set", "item", (1,), "judge", write=True)
        self.assertEqual(spans["retrieval evaluation"][1], "quality evaluation")
        self.assertEqual(spans["retrieval search call evaluation"][1], "retrieval evaluation")
        self.assertEqual(client.start_as_current_observation.call_args_list[0].kwargs["trace_context"],
                         {"trace_id": "trace", "parent_span_id": "root"})
        for name in ("faithfulness evaluation", "relevancy evaluation"):
            self.assertEqual(spans[name][1], "quality evaluation")
            kwargs = spans[name][0].score.call_args.kwargs
            self.assertGreaterEqual(kwargs["metadata"]["duration_seconds"], 0)
        self.assertEqual(result["metrics"]["qm_relevancy_generation"], 0.8)
        self.assertGreaterEqual(result["durations_seconds"]["total"], 0)

    def test_provisional_qrels_skip_retrieval_and_keep_answer_scores(self):
        observations = [
            SimpleNamespace(id="search", name="tool: semantic_search", output={
                "hits": [{"id": "12345678"}]}),
            SimpleNamespace(name="agent run", output={"stopped": "submit", "answer": "answer"}),
            SimpleNamespace(name="query agent model: tool selection and answer", start_time=1,
                            input=[{"role": "tool", "content": "evidence"}], output={}),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "qrels.json"
            path.write_text(json.dumps({"datasets": {"set": {"item": {
                "question": "question", "retrieval_metrics_ready": False,
                "passages": [{"short_id": "12345678", "relevance": "direct"}]}}}}))
            with patch("app.evaluation.metrics.Langfuse"), \
                 patch("app.evaluation.metrics.fetch_observations", return_value=observations), \
                 patch("app.evaluation.metrics.judge_faithfulness", return_value={"score": 1.0}), \
                 patch("app.evaluation.metrics.judge_relevancy", return_value={"score": 0.8}):
                result = score_trace("trace", path, "set", "item", (1,), "judge", write=False)
        self.assertFalse(any("retrieval" in key for key in result["metrics"]))
        self.assertEqual(result["metrics"]["qm_faithfulness_generation"], 1.0)
        self.assertEqual(result["metrics"]["qm_relevancy_generation"], 0.8)

    def test_failed_judge_does_not_prevent_other_metrics(self):
        observations = [
            SimpleNamespace(name="agent run", output={"stopped": "submit", "answer": "answer"}),
            SimpleNamespace(name="query agent model: tool selection and answer", start_time=1,
                            input=[{"role": "tool", "content": "evidence"}], output={}),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "qrels.json"
            path.write_text(json.dumps({"datasets": {"set": {"item": {
                "question": "question", "passages": []}}}}))
            with patch("app.evaluation.metrics.Langfuse"), \
                 patch("app.evaluation.metrics.fetch_observations", return_value=observations), \
                 patch("app.evaluation.metrics.judge_faithfulness", side_effect=RuntimeError("judge unavailable")), \
                 patch("app.evaluation.metrics.judge_relevancy", return_value={"score": 0.8}):
                result = score_trace("trace", path, "set", "item", (1,), "judge", write=False)
        self.assertEqual(result["errors"], ["faithfulness"])
        self.assertIn("judge unavailable", result["faithfulness"]["reason"])
        self.assertEqual(result["metrics"]["qm_relevancy_generation"], 0.8)

    def test_retrieval_only_skips_answer_quality_judges(self):
        observations = [
            SimpleNamespace(id="search", name="tool: semantic_search", output={
                "query": "q", "hits": [{"id": "12345678"}, {"id": "22345678"}, {"id": "32345678"},
                                       {"id": "42345678"}, {"id": "52345678"}]}),
            SimpleNamespace(name="agent run", output={"stopped": "submit", "answer": "answer"}),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "qrels.json"
            path.write_text(json.dumps({"datasets": {"set": {"item": {
                "question": "question", "passages": [{"short_id": "12345678", "relevance": "direct"}]}}}}))
            with patch("app.evaluation.metrics.Langfuse"), \
                 patch("app.evaluation.metrics.fetch_observations", return_value=observations), \
                 patch("app.evaluation.metrics.judge_faithfulness") as faith, \
                 patch("app.evaluation.metrics.judge_relevancy") as relevancy:
                result = score_trace("trace", path, "set", "item", (5,), "judge", write=False,
                                     include_answer_quality=False)
        faith.assert_not_called()
        relevancy.assert_not_called()
        self.assertEqual(result["metrics"]["qm_precision_retrieval_at_5"], 0.2)
        self.assertNotIn("qm_faithfulness_generation", result["metrics"])
        self.assertNotIn("qm_relevancy_generation", result["metrics"])


if __name__ == "__main__":
    unittest.main()
