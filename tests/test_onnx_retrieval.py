"""The optional CPU runtime must stay isolated from released pipelines and indexes."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from unittest import TestCase
from unittest.mock import patch

from app.models import retrieval
from app.pipelines.resolver import resolve


class OnnxRetrievalTests(TestCase):
    def test_override_is_strict_and_preserves_index(self):
        base = resolve("v2.33")
        candidate = resolve("v2.33", {"onnx_retrieval_runtime": True})
        self.assertFalse(base.config.onnx_retrieval_runtime)
        self.assertNotIn("onnx_retrieval_runtime", base.config.manifest())
        self.assertTrue(candidate.config.manifest()["onnx_retrieval_runtime"])
        self.assertNotEqual(base.pipeline_id, candidate.pipeline_id)
        self.assertEqual(base.index, candidate.index)
        self.assertEqual(base.agent_settings.scene_candidate_count, candidate.agent_settings.scene_candidate_count)
        for invalid in ("true", 1, None, [], "other"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                resolve("v2.33", {"onnx_retrieval_runtime": invalid})

    def test_prefetch_context_and_backend_caches(self):
        self.addCleanup(retrieval._embedder_unlocked.cache_clear)
        self.addCleanup(retrieval._reranker_unlocked.cache_clear)
        with patch.object(retrieval, "SentenceTransformer") as torch_embedder, \
                patch.object(retrieval, "CrossEncoder") as torch_reranker, \
                patch.object(retrieval, "load_int8") as load:
            base = retrieval.embedder("test-encoder")
            rank = retrieval.reranker("test-ranker")
            self.assertIs(base, torch_embedder.return_value)
            self.assertIs(rank.model, torch_reranker.return_value)
            with ThreadPoolExecutor(max_workers=1) as pool, self.assertRaisesRegex(ValueError, "exit"):
                with retrieval.retrieval_runtime(onnx=True):
                    worker = pool.submit(copy_context().run, retrieval.embedder, "test-encoder")
                    self.assertIs(worker.result(), load.return_value)
                    self.assertIs(retrieval.embedder("test-encoder"), worker.result())
                    self.assertIs(pool.submit(retrieval.embedder, "test-encoder").result(), base)
                    self.assertIs(retrieval.reranker("test-ranker", quantized=True).model, load.return_value)
                    self.assertEqual(load.call_count, 2)
                    raise ValueError("exit")
            self.assertIs(retrieval.embedder("test-encoder"), base)
            self.assertIs(retrieval.reranker("test-ranker"), rank)

    def test_component_isolation_and_early_model_loading(self):
        config = resolve("v2.33").config
        with patch.object(retrieval, "embedder") as embed, patch.object(retrieval, "reranker") as rank:
            for mode, expected in [(False, (0, 0)), ("embedder", (1, 0)), ("reranker", (0, 1)), (True, (1, 1))]:
                with self.subTest(mode=mode), retrieval.retrieval_runtime(onnx=mode):
                    embed.reset_mock()
                    rank.reset_mock()
                    retrieval.prepare_onnx(config)
                    self.assertEqual((embed.call_count, rank.call_count), expected)

    def test_intermediate_cache_keys_separate_only_active_components(self):
        self.addCleanup(retrieval._reranker_unlocked.cache_clear)
        captured = []

        def read_key(layer, operation, key, **kwargs):
            captured.append((layer, key))
            return []

        with patch.object(retrieval, "_cache_value", side_effect=read_key), \
                patch.object(retrieval, "CrossEncoder"), patch.object(retrieval, "load_int8"):
            for mode in (False, "embedder", "reranker", True):
                with retrieval.retrieval_runtime(onnx=mode):
                    retrieval.encode_query("query", "encoder")
                    retrieval.reranker("ranker").predict([("query", "passage")])
        self.assertEqual([bool(key.get("onnx_int8")) for layer, key in captured],
                         [False, False, True, False, False, True, True, True])
        self.assertEqual(captured[0], captured[4])
        self.assertEqual(captured[1], captured[3])
        self.assertEqual(captured[2], captured[6])
        self.assertEqual(captured[5], captured[7])

    def test_prefill_runtime_only_changes_initial_reranking(self):
        config = resolve("v2.33", {"onnx_retrieval_runtime": "prefill"}).config
        with retrieval.retrieval_runtime(onnx=config.onnx_retrieval_runtime), \
                patch.object(retrieval, "_reranker_unlocked") as rank:
            with retrieval.initial_reranking():
                launched = copy_context()
            launched.run(retrieval.reranker, "ranker", quantized=True)
            rank.assert_called_with("ranker", None, quantized=True, onnx=True)
            retrieval.reranker("ranker", quantized=True)
            rank.assert_called_with("ranker", None, quantized=True, onnx=False)
