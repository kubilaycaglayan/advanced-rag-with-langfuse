"""Version catalog, resolver, and agent instrumentation contracts."""
from __future__ import annotations

import json
import tempfile
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app.agent.state import AgentSettings
from app.agent.submission import _synthesis_rows
from app.agent.instructions import instruction_fingerprint
from app.agent.execution import run_agent
from app.agent.schemas import tool_names
from app.pipelines.catalog import CATALOG, RELEASES, fingerprint, load_catalog
from app.pipelines.resolver import resolve
from app.experiments import execution as experiments_module
from app.experiments.store import enqueue
from app.storage import initialize


class PipelineVersions(TestCase):

    def test_release_fingerprint_detects_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog_path = Path(directory) / "pipelines.md"
            releases_path = Path(directory) / "pipelines.sha256"
            catalog_path.write_text(CATALOG.read_text().replace('"expansion_count": 3', '"expansion_count": 2'))
            releases_path.write_text(RELEASES.read_text())
            with self.assertRaisesRegex(ValueError, "publish a new version"):
                load_catalog(catalog_path, releases_path)

    def test_default_and_derived_resolve(self):
        base = resolve()
        self.assertEqual(base.version, "v2.65")
        self.assertEqual(base.engine, "agent")
        self.assertEqual(base.execution_backend, "langgraph")
        self.assertFalse(base.derived)
        self.assertTrue(base.pipeline_id.startswith("pipeline-v2.65-"))
        self.assertTrue(base.agent_settings.disable_unused_indexes)
        self.assertTrue(base.agent_settings.prune_unuseful_retrieval)
        self.assertTrue(base.agent_settings.prefill_turn1_fastpath)
        self.assertTrue(base.agent_settings.parallel_retrieval_fastpath)
        self.assertTrue(base.agent_settings.backend_dedup_fastpath)
        self.assertTrue(base.agent_settings.skip_wasted_coverage_rewrite)
        self.assertTrue(base.agent_settings.native_plain_text_answers)
        self.assertTrue(base.agent_settings.compact_tool_outputs)
        self.assertTrue(base.agent_settings.fast_retrieval_rerank)
        self.assertTrue(base.agent_settings.turn5_tail_fixes)
        self.assertTrue(base.agent_settings.parallel_prechecks_and_tools)
        self.assertTrue(base.agent_settings.streaming_tool_pipeline)
        derived = resolve("v2.33", {"passage_chars": 600})
        self.assertTrue(derived.derived)
        self.assertTrue(derived.pipeline_id.startswith("derived-v2.33-"))
        self.assertEqual(derived.config.passage_chars, 600)
        self.assertEqual(derived.prompts, {})

    def test_invalid_payload_values(self):
        cases = [lambda: resolve("missing"),
                 lambda: resolve("v2.30", {"candidate_count": 50}),
                 lambda: resolve("v2.30", {"corpus_checksum": "x"}),
                 lambda: resolve("v2.30", {"expansion_count": "three"}),
                 lambda: resolve("v2.30", engine="fixed"),
                 lambda: resolve("v2.30", collection="wrong")]
        for call in cases:
            with self.subTest(call=call), self.assertRaises(ValueError):
                call()

    def test_legacy_engine_alias(self):
        with self.assertRaisesRegex(ValueError, "only the agent"):
            resolve(engine="fixed")
        self.assertEqual(resolve(engine="agent").version, "v2.65")

    def test_catalog_matches_graph_nodes(self):
        declared = {step["name"] for step in load_catalog().get("v2.27")["flow"]}
        from app.agent.graph import build_graph
        self.assertEqual(declared, set(build_graph().get_graph().nodes) - {"__start__", "__end__"})

    def test_agent_prechecks_nudge_and_forced_answer_emit_spans(self):
        spans = []
        def observe(name, **kwargs):
            spans.append(name)
            return nullcontext(None)
        with patch("app.agent.execution.observation", side_effect=observe), \
             patch("app.agent.execution._normalize_question", side_effect=lambda state: (state.question, [])), \
             patch("app.agent.execution._connection_precheck", return_value=None), \
             patch("app.agent.execution._true_account_precheck", return_value=None), \
             patch("app.agent.execution._sequence_precheck", return_value=None), \
             patch("app.agent.execution._moment_precheck", return_value=None), \
             patch("app.models.agent._ollama_chat", return_value={"message": {"content": "No passage found", "tool_calls": []}}):
            result = run_agent("Who?", "fixture", resolve("v2.30").config,
                               settings=AgentSettings(model="qwen3.6:35b", max_turns=1, min_tool_calls=0, initial_scene_probe=False))
        self.assertEqual(result["stopped"], "budget")
        for name in ("connection pre-check", "true account pre-check", "sequence pre-check",
                     "moment pre-check", "no tool nudge", "forced answer"):
            self.assertIn(name, spans)

    def test_query_aware_synthesis_reranking_emits_declared_span(self):
        spans = []

        @contextmanager
        def observe(name, **kwargs):
            spans.append(name)
            yield SimpleNamespace(update=lambda **fields: None)

        rows = [
            {"id": "passage-1", "text": "focused evidence"},
            {"id": "passage-2", "text": "other evidence"},
            {"id": "passage-3", "text": "third evidence"},
        ]
        state = SimpleNamespace(
            evidence={row["id"]: row for row in rows},
            order=[row["id"] for row in rows],
            focus=["passage-1"],
            question="Who?",
            retrieval_queries={},
            settings=SimpleNamespace(query_aware_reranking=True),
            config=SimpleNamespace(reranker_model=SimpleNamespace(name="reranker", revision="rev")),
        )

        class Reranker:
            def __init__(self):
                self.calls = 0

            def predict(self, pairs, **kwargs):
                self.calls += 1
                return [0.9] if self.calls == 1 else [0.8, 0.7]

        with patch("app.agent.submission.observation", side_effect=observe), \
             patch("app.agent.submission.reranker", return_value=Reranker()):
            selected = _synthesis_rows(state, limit=2)

        self.assertEqual([row["id"] for row in selected], ["passage-1", "passage-2"])
        self.assertIn("query-aware evidence reranking", spans)



    def test_dataset_execution_refreshes_cache_and_dispatches_v2_16(self):
        item = SimpleNamespace(id="item-1", input={"question": "Who?"}, expected_output={"answer": "A"}, metadata={})
        dataset = SimpleNamespace(id="dataset-1", name="QA.csv", items=[item])
        manifest = {"pipeline_id": "pipeline-v2.30-12345678", "pipeline_version": "v2.30", "pipeline_derived": False}
        evaluators = {name: {"id": name, "name": name, "version": 1,
                             "model_config": {"model": "qwen3:8b"}, "prompt": []}
                      for name in ("answer_correctness_v2", "citation_support_v1")}

        class Client:
            def flush(self):
                pass
            def run_experiment(self, **kwargs):
                output = kwargs["task"](item=item)
                return SimpleNamespace(dataset_run_id="run-1", dataset_run_url="https://example.test/run",
                                       experiment_id="experiment-1", item_results=[SimpleNamespace(
                                           item=item, trace_id="trace-1", output=output,
                                           evaluations=[SimpleNamespace(name="answer_correctness_v2", value=1.0),
                                                        SimpleNamespace(name="citation_support_v1", value=1.0)])])

        cache_modes = []

        @contextmanager
        def record_cache_mode(mode, layers, scope):
            cache_modes.append((mode, tuple(layers)))
            yield

        with tempfile.TemporaryDirectory() as directory, patch.dict("os.environ", {"EXPERIMENT_DATA_DIR": str(Path(directory) / "millennium")}):
            initialize()
            enqueue("execution-v2.30", {"dataset_name": "QA.csv", "pipeline": "v2.30", "settings": {}}, None)
            with patch.object(experiments_module, "_client", return_value=Client()), \
                 patch.object(experiments_module, "_dataset_for", return_value=(dataset, datetime(2026, 10, 20, tzinfo=timezone.utc))), \
                 patch.object(experiments_module, "load_managed_evaluators", return_value=evaluators), \
                 patch.object(experiments_module, "build_index", return_value={"collection": resolve("v2.30").index["collection"]}), \
                 patch.object(experiments_module, "_fingerprints", return_value=(manifest, {"evaluator_id": "eval-1"}, "checksum")), \
                 patch.object(experiments_module, "_flush_client", return_value={"completed": True, "error": None}), \
                 patch.object(experiments_module, "_verify_trace_upload", return_value=None), \
                 patch.object(experiments_module, "propagate_attributes", return_value=nullcontext()), \
                 patch.object(experiments_module, "use_intermediate_cache", side_effect=record_cache_mode), \
                 patch.object(experiments_module.answer_cache, "lookup") as lookup, \
                 patch.object(experiments_module, "run_resolved_pipeline", return_value={"answer": "A", "citations": [], "evidence": ""}) as runner:
                result = experiments_module.execute_execution("execution-v2.30")
            recorded = json.loads((Path(directory) / "millennium" / "executions" / "execution-v2.30" / "manifest.json").read_text())
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["pipeline_version"], "v2.30")
        self.assertFalse(recorded["pipeline"]["pipeline_derived"])
        self.assertEqual(runner.call_args.args[1].engine, "agent")
        self.assertEqual(cache_modes[0][0], "refresh")
        lookup.assert_not_called()


class SupportedCatalog(TestCase):
    def test_current_and_baseline_releases_are_supported(self):
        catalog = load_catalog()
        self.assertEqual({version for version, block in catalog.versions.items()
                          if block["status"] == "released"}, set(catalog.releases))
        self.assertEqual(catalog.get("v2.65")["status"], "released")
        self.assertEqual(catalog.get("v2.64")["status"], "released")
        self.assertEqual(catalog.get("v2.59")["status"], "released")
        self.assertEqual(catalog.get("v2.51")["status"], "released")
        self.assertEqual(catalog.get("v2.34")["status"], "released")
        self.assertEqual(catalog.default, "v2.65")
        self.assertIn("v2.33", catalog.versions)
        self.assertIn("v2.32", catalog.versions)
        self.assertIn("v2.31", catalog.versions)
        self.assertIn("v2.30", catalog.versions)
        for version in ("v1", "v2", *(f"v2.{i}" for i in range(2, 22)), "v2.171"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "unknown pipeline"):
                resolve(version)

    def test_instruction_tampering_is_rejected(self):
        with patch("app.pipelines.resolver.target_instruction_fingerprint", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "agent instructions differ"):
                resolve()

    def test_candidate_resolves_both_providers_with_separate_identity(self):
        from app.settings_definitions import AgentSettings
        from app.answering.cache_identity import answer_cache_identity
        from app.agent.instructions import target_instruction_fingerprint
        legacy = resolve("v2.30")
        for provider in ("ollama", "openai"):
            with self.subTest(provider=provider):
                run = resolve("v2.30", {"agent_provider": provider})
                self.assertIs(type(run.agent_settings), AgentSettings)
                self.assertEqual(run.execution_backend, "langgraph")
                self.assertEqual(run.agent_settings.provider, provider)
                self.assertNotIn("premise_early_stop", run.agent_settings.__dict__)
                self.assertEqual(load_catalog().get("v2.30")["agent"]["instruction_fingerprint"], target_instruction_fingerprint())
                self.assertNotEqual(answer_cache_identity("Q", run, run.index["collection"]),
                                    answer_cache_identity("Q", legacy, legacy.index["collection"]))
        for value in (True, False, None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "settings not used"):
                resolve("v2.30", {"premise_early_stop": value})
        with patch("app.pipelines.resolver.target_instruction_fingerprint", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "agent instructions differ"):
                resolve("v2.30")
        self.assertEqual(resolve().execution_backend, "langgraph")


class AdoptedCombination(TestCase):
    def test_renamed_release_preserves_v2_29_behavior(self):
        baseline = resolve("v2.29")
        v230 = resolve("v2.30")
        v231 = resolve("v2.31")
        v232 = resolve("v2.32")
        current = resolve()
        self.assertEqual(v230.version, "v2.30")
        self.assertFalse(v230.derived)
        self.assertEqual(v230.agent_settings, baseline.agent_settings)
        self.assertEqual(v230.config, baseline.config)
        self.assertEqual(v231.version, "v2.31")
        self.assertFalse(v231.derived)
        self.assertTrue(v231.agent_settings.disable_unused_indexes)
        self.assertTrue(v231.agent_settings.prune_unuseful_retrieval)
        self.assertFalse(v231.agent_settings.prefill_turn1_fastpath)
        self.assertFalse(v231.agent_settings.parallel_retrieval_fastpath)
        self.assertFalse(v231.agent_settings.backend_dedup_fastpath)
        self.assertFalse(v231.agent_settings.skip_wasted_coverage_rewrite)
        self.assertEqual(v232.version, "v2.32")
        self.assertFalse(v232.derived)
        self.assertTrue(v232.agent_settings.prefill_turn1_fastpath)
        self.assertTrue(v232.agent_settings.parallel_retrieval_fastpath)
        self.assertTrue(v232.agent_settings.backend_dedup_fastpath)
        self.assertTrue(v232.agent_settings.skip_wasted_coverage_rewrite)
        self.assertFalse(v232.agent_settings.native_plain_text_answers)
        self.assertFalse(v232.agent_settings.compact_tool_outputs)
        self.assertFalse(v232.agent_settings.fast_retrieval_rerank)
        self.assertFalse(v232.agent_settings.turn5_tail_fixes)
        self.assertFalse(v232.agent_settings.parallel_prechecks_and_tools)
        self.assertFalse(v232.agent_settings.streaming_tool_pipeline)
        self.assertEqual(current.version, "v2.65")
        self.assertFalse(current.derived)
        self.assertTrue(current.agent_settings.location_metadata_prefill)
        self.assertTrue(current.agent_settings.neighbour_tail_reading)
        self.assertTrue(current.agent_settings.clean_uncited_review)
        self.assertTrue(current.agent_settings.disable_unused_indexes)
        self.assertTrue(current.agent_settings.prune_unuseful_retrieval)
        self.assertTrue(current.agent_settings.prefill_turn1_fastpath)
        self.assertTrue(current.agent_settings.parallel_retrieval_fastpath)
        self.assertTrue(current.agent_settings.backend_dedup_fastpath)
        self.assertTrue(current.agent_settings.skip_wasted_coverage_rewrite)
        self.assertTrue(current.agent_settings.native_plain_text_answers)
        self.assertTrue(current.agent_settings.compact_tool_outputs)
        self.assertTrue(current.agent_settings.fast_retrieval_rerank)
        self.assertTrue(current.agent_settings.turn5_tail_fixes)
        self.assertTrue(current.agent_settings.parallel_prechecks_and_tools)
        self.assertTrue(current.agent_settings.streaming_tool_pipeline)
        self.assertFalse(v230.agent_settings.disable_unused_indexes)
        self.assertFalse(v230.agent_settings.prune_unuseful_retrieval)
        catalog = load_catalog()
        self.assertEqual(catalog.releases["v2.27"],
                         "871729b24c78056a8b99031ee2e3b4338b0d93f87608c11e8cb40197d51e7512")
        self.assertEqual(catalog.get("v2.29")["models"]["generation_model"],
                         catalog.get("v2.30")["models"]["query_transformation_model"])
        self.assertNotIn("generation_model", catalog.get("v2.30")["models"])
        self.assertNotIn("generation_model", current.config.manifest())
        self.assertIn("query_transformation_model", current.config.manifest())
