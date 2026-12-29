"""Unit tests for opt-in latency optimization settings and helpers."""
from __future__ import annotations

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from app.agent.execution import run_agent
from app.agent.instructions import target_instruction_fingerprint
from app.agent.state import AgentSettings
from app.pipelines.catalog import load_catalog
from app.pipelines.resolver import resolve
from tests.test_agent_execution_contract import A, B, ExecutionHarness, call, reply, submit


class LatencyOptimizationsItem1(unittest.TestCase):
    def test_prefilled_abstention_skip_retains_relevant_evidence_guard(self):
        from app.agent.latency import should_skip_abstention_synthesis
        from types import SimpleNamespace
        st = SimpleNamespace(
            settings=AgentSettings(skip_redundant_synthesis=True,
                                   skip_prefilled_abstention_synthesis=True),
            trace=[{"tool": "initial scene probe", "result_ids": ["aaaaaaaa"]},
                   {"tool": "index prefill", "result_ids": ["bbbbbbbb"]}],
            tool_calls=1, question="What causes a total solar eclipse?",
            evidence={"aaaaaaaa": {"text": "A person opened the door."}})
        answer = "The books do not contain this information."
        self.assertTrue(should_skip_abstention_synthesis(st, answer, [], "submit", False))
        st.evidence["aaaaaaaa"]["text"] = "A total solar eclipse occurs when the Moon blocks sunlight."
        self.assertFalse(should_skip_abstention_synthesis(st, answer, [], "submit", False))
        st.evidence["aaaaaaaa"]["text"] = "A person opened the door."
        self.assertFalse(should_skip_abstention_synthesis(st, answer, ["aaaaaaaa"], "submit", False))
        self.assertFalse(should_skip_abstention_synthesis(st, answer, [], "content", False))
        st.trace[1]["error"] = "failed"
        self.assertFalse(should_skip_abstention_synthesis(st, answer, [], "submit", False))
        self.assertTrue(resolve("v2.30", {"skip_prefilled_abstention_synthesis": True})
                        .agent_settings.skip_prefilled_abstention_synthesis)
        with self.assertRaises(ValueError):
            resolve("v2.30", {"skip_prefilled_abstention_synthesis": "yes"})

    def test_first_pass_citations_is_opt_in_and_preserves_repair(self):
        from app.agent.latency import system_prompt_for
        baseline = resolve("v2.30", {"first_pass_citations": False})
        candidate = resolve("v2.30", {"first_pass_citations": True})
        self.assertFalse(baseline.agent_settings.first_pass_citations)
        self.assertTrue(candidate.derived)
        original = system_prompt_for(baseline.agent_settings, None)
        changed = system_prompt_for(candidate.agent_settings, None)
        self.assertTrue(changed.startswith(original))
        self.assertIn("inside the answer string", changed)
        self.assertEqual(candidate.agent_settings.skip_redundant_synthesis,
                         baseline.agent_settings.skip_redundant_synthesis)
        with self.assertRaises(ValueError):
            resolve("v2.30", {"first_pass_citations": "true"})


    def test_v2_23_fingerprints_unchanged(self):
        released = load_catalog().get("v2.30")["agent"]
        self.assertEqual(target_instruction_fingerprint(), released["instruction_fingerprint"])

    def test_v2_23_default_and_luna_override_resolve(self):
        default_run = resolve()
        self.assertEqual(default_run.version, "v2.65")
        self.assertFalse(default_run.derived)
        s = default_run.agent_settings
        self.assertEqual(s.provider, "ollama")
        self.assertEqual(s.model, "qwen4:35b-a3b")
        self.assertEqual(s.max_turns, 3)
        self.assertEqual(s.min_tool_calls, 2)
        self.assertTrue(s.final_turn_warning)
        self.assertEqual(s.budget_handoff_mode, "preserve_cache")
        self.assertEqual(s.verification_mode, "off")
        self.assertTrue(s.preserve_kv_cache_compaction)
        self.assertTrue(s.skip_redundant_synthesis)
        self.assertTrue(s.smart_index_tools)
        self.assertTrue(s.index_prefill)
        self.assertTrue(s.compact_tool_schemas)
        self.assertTrue(s.disable_unused_indexes)
        self.assertTrue(s.prune_unuseful_retrieval)
        self.assertTrue(s.prefill_turn1_fastpath)
        self.assertTrue(s.parallel_retrieval_fastpath)
        self.assertTrue(s.backend_dedup_fastpath)
        self.assertTrue(s.skip_wasted_coverage_rewrite)
        self.assertTrue(s.native_plain_text_answers)
        self.assertTrue(s.compact_tool_outputs)
        self.assertTrue(s.fast_retrieval_rerank)
        self.assertTrue(s.turn5_tail_fixes)
        self.assertTrue(s.parallel_prechecks_and_tools)
        self.assertTrue(s.streaming_tool_pipeline)

        luna_run = resolve("v2.30", {"agent_provider": "openai"})
        self.assertEqual(luna_run.version, "v2.30")
        self.assertTrue(luna_run.derived)
        ls = luna_run.agent_settings
        self.assertEqual(ls.provider, "openai")
        self.assertEqual(ls.model, "gpt-6-luna")
        self.assertEqual(ls.reasoning_effort, "none")
        self.assertEqual(ls.min_tool_calls, 2)
        self.assertEqual(ls.budget_handoff_mode, "preserve_cache")
        self.assertEqual(ls.verification_mode, "off")
        self.assertTrue(ls.index_prefill)
        self.assertTrue(ls.compact_tool_schemas)

    def test_resolver_accepts_item1_overrides(self):
        resolved = resolve("v2.30", {
            "agent_provider": "ollama",
            "agent_model": "qwen4:35b-a3b",
            "final_turn_warning": True,
            "budget_handoff_mode": "preserve_cache",
        })
        self.assertTrue(resolved.agent_settings.final_turn_warning)
        self.assertEqual(resolved.agent_settings.budget_handoff_mode, "preserve_cache")
        with self.assertRaises(ValueError):
            resolve("v2.30", {"budget_handoff_mode": "invalid"})

    def test_final_turn_warning_appended_on_last_turn_and_bypasses_min_calls(self):
        settings = AgentSettings(
            initial_scene_probe=False,
            max_turns=2,
            min_tool_calls=4,
            final_turn_warning=True,
        )
        with ExecutionHarness([
            reply(calls=[call("semantic_search", {"query": "report"})]),
            reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
            reply('{"supported":true,"reason":"stated"}'),
        ], settings=settings) as h:
            result = h.run()
            self.assertEqual(result["stopped"], "submit")
            self.assertEqual(result["turns"], 2)
            # Turn 1 had no final-turn warning; Turn 2 did
            self.assertNotIn("Final turn:", h.calls[0]["messages"][-1]["content"])
            self.assertIn("Final turn:", h.calls[1]["messages"][-1]["content"])

    def test_final_turn_drops_unknown_ids_when_valid_ids_present(self):
        settings = AgentSettings(
            initial_scene_probe=False,
            max_turns=2,
            min_tool_calls=4,
            final_turn_warning=True,
        )
        with ExecutionHarness([
            reply(calls=[call("semantic_search", {"query": "report"})]),
            reply(calls=[submit("Ada wrote it [aaaaaaaa] [deadbeef].", ("aaaaaaaa", "deadbeef"))]),
            reply('{"supported":true,"reason":"stated"}'),
        ], settings=settings) as h:
            result = h.run()
            self.assertEqual(result["stopped"], "submit")
            self.assertEqual(result["passage_ids"], ["aaaaaaaa"])
            self.assertNotIn("deadbeef", result["answer"])

    def test_preserve_cache_budget_handoff_keeps_tools_and_extracts_submit_answer(self):
        settings = AgentSettings(
            initial_scene_probe=False,
            max_turns=1,
            min_tool_calls=0,
            budget_handoff_mode="preserve_cache",
        )
        with ExecutionHarness([
            reply(calls=[call("semantic_search", {"query": "report"})]),
            reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
        ], settings=settings) as h:
            with patch("app.agent.latency._tracked_agent_chat") as mocked_chat:
                mocked_chat.return_value = reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))])
                result = h.run()
                self.assertEqual(result["stopped"], "budget")
                self.assertEqual(result["passage_ids"], ["aaaaaaaa"])
                self.assertIn("[E1]", result["answer"])
                # Verify tool specs were preserved and compact=False was passed
                args, kwargs = mocked_chat.call_args
                self.assertIsNotNone(args[2])  # runtime.tool_specs passed
                self.assertEqual(args[3], "forced answer")
                self.assertIs(kwargs.get("compact"), False)

    def test_preserve_cache_budget_handoff_accepts_plain_text_citations(self):
        settings = AgentSettings(
            initial_scene_probe=False,
            max_turns=1,
            min_tool_calls=0,
            budget_handoff_mode="preserve_cache",
        )
        with ExecutionHarness([
            reply(calls=[call("semantic_search", {"query": "report"})]),
        ], settings=settings) as h:
            with patch("app.agent.latency._tracked_agent_chat") as mocked_chat:
                mocked_chat.return_value = reply("Ada wrote the report [aaaaaaaa].")
                result = h.run()
                self.assertEqual(result["stopped"], "budget")
                self.assertEqual(result["passage_ids"], ["aaaaaaaa"])
                self.assertIn("[E1]", result["answer"])


    def test_verification_mode_gated_skips_low_risk_and_verifies_premise(self):
        settings = AgentSettings(
            initial_scene_probe=False,
            max_turns=2,
            min_tool_calls=0,
            verification_mode="gated",
        )
        # Low-risk submission (no premise_evidence): no verifier LLM call is made.
        with ExecutionHarness([
            reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
        ], seed=[A], settings=settings) as h:
            result = h.run()
            self.assertEqual(result["stopped"], "submit")
            self.assertEqual([c["purpose"] for c in h.calls], ["tool selection and answer"])

        # High-risk submission (premise_evidence present): compact verifier runs.
        with ExecutionHarness([
            reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
        ], seed=[A, B], settings=settings) as h:
            with patch("app.agent.latency._tracked_agent_chat") as mocked_verify:
                mocked_verify.return_value = reply('{"supported":true,"reason":"consistent"}')
                # Inject premise_evidence via tool handler or seed? Patch _premise_probe? Easier: set on state via tool.
                def tool_with_premise(state, name, arguments):
                    if name == "semantic_search":
                        state.premise_evidence = ["bbbbbbbb"]
                        return {"hits": [{"id": "bbbbbbbb"}]}, False
                    from app.agent.tools.submission import _tool_submit_answer
                    return _tool_submit_answer(state, arguments)
                h.tool_handler = tool_with_premise
                h.replies = iter([
                    reply(calls=[call("semantic_search", {"query": "q"}),
                                 submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
                ])
                result = h.run()
                self.assertEqual(result["stopped"], "submit")
                mocked_verify.assert_called_once()
                self.assertEqual(mocked_verify.call_args.args[3], "submission verification")

    def test_verification_mode_off_skips_even_with_premise_evidence(self):
        settings = AgentSettings(
            initial_scene_probe=False,
            max_turns=2,
            min_tool_calls=0,
            verification_mode="off",
        )
        with ExecutionHarness([
            reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
        ], seed=[A], settings=settings) as h:
            result = h.run()
            self.assertEqual(result["stopped"], "submit")
            self.assertEqual([c["purpose"] for c in h.calls], ["tool selection and answer"])


    def test_preserve_kv_cache_compaction_avoids_midloop_mutation_and_clips_at_append(self):
        from app.agent.latency import compaction_budget_for, tool_clip_limit_for
        from app.context.conversation import _compact
        legacy = AgentSettings()
        self.assertIsNone(compaction_budget_for(legacy))
        enabled = AgentSettings(preserve_kv_cache_compaction=True, context_length=16384)
        budget = compaction_budget_for(enabled)
        self.assertGreater(budget, 45000)

        # 25k chars compacts under legacy (22k) but stays untouched under preserve_kv_cache_compaction
        msgs_legacy = [{"role": "tool", "tool_call_id": f"c{i}", "content": "x" * 3500} for i in range(8)]
        msgs_preserved = deepcopy(msgs_legacy)
        _compact(msgs_legacy, budget=compaction_budget_for(legacy))
        _compact(msgs_preserved, budget=compaction_budget_for(enabled))
        self.assertIn("compacted", msgs_legacy[0]["content"])
        self.assertEqual(msgs_preserved[0]["content"], "x" * 3500)

        # Append-time clip limit is active when enabled
        with ExecutionHarness([
            reply(calls=[call("semantic_search", {"query": "q"})]),
            reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
        ], settings=AgentSettings(initial_scene_probe=False, min_tool_calls=0,
                                  preserve_kv_cache_compaction=True, verification_mode="off")) as h:
            h.run()
            self.assertEqual(tool_clip_limit_for(h.state), 4500)


    def test_agent_min_tool_calls_override_resolves_and_validates(self):
        resolved = resolve("v2.30", {"agent_min_tool_calls": 2})
        self.assertEqual(resolved.agent_settings.min_tool_calls, 2)
        with self.assertRaises(ValueError):
            resolve("v2.30", {"agent_min_tool_calls": -1})


    def test_skip_redundant_synthesis_on_clean_abstention_and_well_cited_answer(self):
        # 1. Clean out-of-corpus submit_answer abstention skips _synthesize
        settings = AgentSettings(
            initial_scene_probe=False,
            min_tool_calls=2,
            verification_mode="off",
            skip_redundant_synthesis=True,
        )
        with ExecutionHarness([
            reply(calls=[call("semantic_search", {"query": "Mona Lisa"}),
                         submit("The books do not contain information about who painted the Mona Lisa.", ())]),
        ], seed=[A], settings=settings, question="Who painted the Mona Lisa?") as h:
            result = h.run()
            self.assertEqual(result["stopped"], "submit")
            self.assertEqual([c["purpose"] for c in h.calls], ["tool selection and answer"])

        # 2. Nuanced well-cited answer mentioning "do not state" skips _synthesize
        long_answer = (
            "The books do not state the exact phrase 'savior complex', however the passages repeatedly show "
            "Ada writing reports and Bea reading them while protecting vulnerable colleagues across multiple scenes "
            "in the trilogy [aaaaaaaa] [bbbbbbbb]."
        )
        with ExecutionHarness([
            reply(calls=[call("semantic_search", {"query": "savior"}),
                         submit(long_answer, ("aaaaaaaa", "bbbbbbbb"))]),
        ], seed=[A, B], settings=settings) as h:
            result = h.run()
            self.assertEqual(result["stopped"], "submit")
            self.assertEqual([c["purpose"] for c in h.calls], ["tool selection and answer"])

    def test_final_turn_skips_coverage_gap_bounce(self):
        from app.agent.tools.coverage import _coverage_gap
        from types import SimpleNamespace
        st = SimpleNamespace(
            question="what happened to Martin Vanger?",
            coverage_checks=0,
            turns=5,
            settings=AgentSettings(final_turn_warning=True, max_turns=5),
        )
        self.assertIsNone(_coverage_gap(st, "Martin crashed his car."))


    def test_smart_index_tools_query_centered_snippet_and_lexical_abstention_guard(self):
        from app.agent.latency import query_centered_passage, should_skip_abstention_synthesis
        from types import SimpleNamespace
        long_text = ("Intro text about morning coffee and checking email. " * 12) + (
            "She put on a T-shirt with the slogan ARMAGEDDON WAS YESTERDAY."
        )
        row = {"id": "a1dd6e66-0000", "book": "Dragon Tattoo", "chapter": "Ch 18", "paragraph": 5, "text": long_text}
        snippet = query_centered_passage(row, 160, "Armageddon")
        self.assertIn("ARMAGEDDON WAS YESTERDAY", snippet["text"])
        self.assertTrue(snippet["text"].startswith("…"))

        # Lexical abstention guard must NOT skip synthesis when evidence contains "Armageddon"
        st = SimpleNamespace(
            question="What is armageddon?",
            evidence={"a1dd6e66": row},
            tool_calls=3,
            settings=AgentSettings(skip_redundant_synthesis=True),
        )
        self.assertFalse(
            should_skip_abstention_synthesis(
                st, "The books do not contain the term Armageddon.", [], "submit", False
            )
        )
        # But out-of-corpus "Mona Lisa" has no matching terms -> DOES skip synthesis
        st_ooc = SimpleNamespace(
            question="Who painted the Mona Lisa?",
            evidence={"a1dd6e66": row},
            tool_calls=3,
            settings=AgentSettings(skip_redundant_synthesis=True),
        )
        self.assertTrue(
            should_skip_abstention_synthesis(
                st_ooc, "The books do not contain information about the Mona Lisa.", [], "submit", False
            )
        )

    def test_read_scene_fallback_resolves_passage_id_when_smart_index_tools_enabled(self):
        from app.agent.tools.scenes import _tool_read_scene
        from types import SimpleNamespace
        st = SimpleNamespace(
            collection="fixture",
            config=None,
            settings=AgentSettings(smart_index_tools=True),
            evidence={"aaaaaaaa": A},
        )
        with patch("app.agent.tools.scenes.scene_lookup", return_value=(None, "no scene with id 'aaaaaaaa'")), \
             patch("app.agent.tools.reading._tool_read_passage", return_value={"passage": A, "passages": [A]}) as mocked_rp:
            out = _tool_read_scene(st, {"scene_id": "aaaaaaaa"})
            self.assertEqual(out.get("resolved_as"), "passage")
            mocked_rp.assert_called_once()


    def test_index_prefill_appends_bm25_and_semantic_leads(self):
        settings = AgentSettings(
            initial_scene_probe=False,
            min_tool_calls=2,
            straightforward_min_tool_calls=1,
            verification_mode="off",
            index_prefill=True,
        )
        with ExecutionHarness([
            reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
        ], settings=settings) as h:
            with patch("app.retrieval.search.keyword_search", return_value=[dict(A, keyword_score=5.0)]), \
                 patch("app.agent.tools.search._semantic_rows", return_value=[dict(B, score=0.9)]), \
                 patch("app.entity_cards.readers.selected_cards", return_value=None):
                result = h.run()
                self.assertEqual(result["stopped"], "submit")
                self.assertEqual(result["turns"], 1)
                self.assertTrue(any("Initial index retrieval" in m.get("content", "") for m in h.calls[0]["messages"]))


    def test_compact_tool_schemas_trims_prompt_and_tools_while_leaving_v2_20_untouched(self):
        from app.agent.latency import COMPACT_SYSTEM_PROMPT
        settings = AgentSettings(
            initial_scene_probe=False,
            min_tool_calls=0,
            verification_mode="off",
            compact_tool_schemas=True,
        )
        with ExecutionHarness([
            reply(calls=[submit("Ada wrote it [aaaaaaaa].", ("aaaaaaaa",))]),
        ], seed=[A], settings=settings) as h:
            result = h.run()
            self.assertEqual(result["stopped"], "submit")
            self.assertEqual(h.calls[0]["messages"][0]["content"], COMPACT_SYSTEM_PROMPT)
            tool_list = [spec["function"]["name"] for spec in h.calls[0]["tools"]]
            self.assertEqual(len(tool_list), 9)
            self.assertNotIn("expand_query", tool_list)
            self.assertNotIn("scene_moment", tool_list)


    def test_read_passage_attaches_scene_context_when_smart_index_tools_enabled(self):
        from app.agent.tools.reading import _tool_read_passage
        from types import SimpleNamespace
        st = SimpleNamespace(
            collection="fixture",
            config=None,
            settings=AgentSettings(smart_index_tools=True),
            remember=lambda rows: None,
            focus_on=lambda rows: None,
        )
        with patch("app.agent.tools.reading.resolve_passage_id", return_value=(A, None)), \
             patch("app.agent.tools.reading.passage_access", side_effect=lambda _collection, reader, **_kwargs: reader([A, B])), \
             patch("app.agent.latency.scene_context_for_passage",
                   return_value=[{"scene_id": "889467df", "summary": "Blomkvist enters Salander's home."}]):
            out = _tool_read_passage(st, {"id": "aaaaaaaa"})
            self.assertEqual(out["scene_context"][0]["scene_id"], "889467df")


    def test_v2_31_combined_final_flags_resolve_and_preserve_release_fingerprint(self):
        base = resolve("v2.31")
        derived = resolve("v2.31", {
            "prefill_turn1_fastpath": True,
            "parallel_retrieval_fastpath": True,
            "backend_dedup_fastpath": True,
            "skip_wasted_coverage_rewrite": True,
        })
        self.assertFalse(base.derived)
        self.assertTrue(derived.derived)
        self.assertEqual(base.fingerprint, derived.fingerprint)
        self.assertTrue(derived.agent_settings.prefill_turn1_fastpath)
        self.assertTrue(derived.agent_settings.parallel_retrieval_fastpath)
        self.assertTrue(derived.agent_settings.backend_dedup_fastpath)
        self.assertTrue(derived.agent_settings.skip_wasted_coverage_rewrite)


    def test_prefill_turn1_fastpath_allows_turn1_submit_on_non_straightforward_question(self):
        from app.agent.tools.submission import minimum_tool_calls
        from types import SimpleNamespace
        st = SimpleNamespace(
            question="Harriet flees to what country?",
            settings=AgentSettings(min_tool_calls=2, straightforward_min_tool_calls=1, prefill_turn1_fastpath=True),
            turns=1,
            speech_hint=None,
            evidence={"aaaaaaaa": A},
        )
        self.assertEqual(minimum_tool_calls(st, for_submission=True), 1)
        st_off = SimpleNamespace(**{**st.__dict__, "settings": AgentSettings(min_tool_calls=2, straightforward_min_tool_calls=1)})
        self.assertEqual(minimum_tool_calls(st_off, for_submission=True), 2)


    def test_skip_wasted_coverage_rewrite_skips_well_cited_substantive_answer(self):
        from app.agent.latency import should_skip_coverage_rewrite
        from types import SimpleNamespace
        answer = "A" * 200 + " [aaaaaaaa] [bbbbbbbb]."
        st = SimpleNamespace(settings=AgentSettings(skip_wasted_coverage_rewrite=True))
        self.assertTrue(should_skip_coverage_rewrite(st, answer, ["aaaaaaaa", "bbbbbbbb"], {"outcome"}))
        st_off = SimpleNamespace(settings=AgentSettings(skip_redundant_synthesis=True))
        self.assertFalse(should_skip_coverage_rewrite(st_off, answer, ["aaaaaaaa", "bbbbbbbb"], {"outcome"}))


    def test_v2_32_combined_single_model_flags_resolve_and_preserve_release_fingerprint(self):
        base = resolve("v2.32")
        derived = resolve("v2.32", {
            "native_plain_text_answers": True,
            "compact_tool_outputs": True,
            "fast_retrieval_rerank": True,
            "turn5_tail_fixes": True,
            "parallel_prechecks_and_tools": True,
            "streaming_tool_pipeline": True,
        })
        self.assertFalse(base.derived)
        self.assertTrue(derived.derived)
        self.assertEqual(base.fingerprint, derived.fingerprint)
        self.assertTrue(derived.agent_settings.native_plain_text_answers)
        self.assertTrue(derived.agent_settings.compact_tool_outputs)
        self.assertTrue(derived.agent_settings.fast_retrieval_rerank)
        self.assertTrue(derived.agent_settings.turn5_tail_fixes)
        self.assertTrue(derived.agent_settings.parallel_prechecks_and_tools)
        self.assertTrue(derived.agent_settings.streaming_tool_pipeline)


    def test_native_plain_text_answers_omits_submit_answer_schema_and_accepts_cited_and_abstention(self):
        from app.agent.latency import maybe_review_native_plain_text, tool_specs_for
        from app.agent.state import AgentRuntime, ExecutionState
        from app.pipelines.config import ResolvedPipelineConfig
        st = ExecutionState(
            question="Who painted the Mona Lisa?",
            asked="Who painted the Mona Lisa?",
            collection="c",
            config=ResolvedPipelineConfig(),
            settings=AgentSettings(
                compact_tool_schemas=True,
                disable_unused_indexes=True,
                prefill_turn1_fastpath=True,
                native_plain_text_answers=True,
                min_tool_calls=2,
                verification_mode="off",
            ),
            started=0.0,
            turns=1,
            evidence={"aaaaaaaa": A},
        )
        specs = tool_specs_for(st, lambda: [])
        names = [s["function"]["name"] for s in specs]
        self.assertNotIn("submit_answer", names)
        st.pending_content = "The source texts do not contain this information."
        handled = maybe_review_native_plain_text(st, AgentRuntime())
        self.assertTrue(handled)
        self.assertEqual(st.route, "final")
        self.assertEqual(st.candidate_passage_ids, [])


    def test_compact_tool_outputs_stubs_already_shown_snippets_and_scenes(self):
        from app.agent.latency import format_tool_message
        from app.agent.state import ExecutionState
        from app.pipelines.config import ResolvedPipelineConfig
        st = ExecutionState(
            question="Test?",
            asked="Test?",
            collection="c",
            config=ResolvedPipelineConfig(),
            settings=AgentSettings(compact_tool_outputs=True, preserve_kv_cache_compaction=True),
            started=0.0,
            trace=[{"tool": "initial scene probe", "result_ids": ["aaaaaaaa"], "scene_id": "11111111"}],
        )
        msg = format_tool_message(st, "semantic_search", {
            "query": "test",
            "hits": [
                {"id": "aaaaaaaa", "book": "Book 1", "chapter": "CH 1", "paragraph": 1, "score": 3.5, "text": "Dup text"},
                {"id": "bbbbbbbb", "book": "Book 1", "chapter": "CH 2", "paragraph": 2, "score": 2.1, "text": "Fresh text"},
            ],
        })
        self.assertIn("(already shown earlier)", msg)
        self.assertNotIn("Dup text", msg)
        self.assertIn("Fresh text", msg)


    def test_extract_explicit_moment_guards_unresolved_leading_pronouns(self):
        from app.retrieval.moments import _extract_explicit_moment
        self.assertEqual(
            _extract_explicit_moment("What did X say when she saw Y in the kitchen?"),
            "",
        )
        self.assertEqual(
            _extract_explicit_moment("When Alice found Bob wounded on the bench, he reached out. And then what did Bob say?"),
            "Alice found Bob wounded on the bench, he reached out",
        )


    def test_turn5_tail_fixes_direct_premise_resolution(self):
        from app.agent.latency import maybe_direct_premise_turn1
        from app.agent.state import AgentRuntime, ExecutionState
        from app.pipelines.config import ResolvedPipelineConfig
        alive_row = {"id": "cccccccc-0000-0000-0000-000000000000", "text": "Harriet smiled: I'm alive, Mikael."}
        st = ExecutionState(
            question="Who killed Harriet?",
            asked="Who killed Harriet?",
            collection="c",
            config=ResolvedPipelineConfig(),
            settings=AgentSettings(turn5_tail_fixes=True),
            started=0.0,
            turns=1,
            evidence={"cccccccc": alive_row},
            premise_evidence=["cccccccc"],
        )
        handled = maybe_direct_premise_turn1(st, AgentRuntime())
        self.assertTrue(handled)
        self.assertEqual(st.route, "review")
        self.assertIn("alive", st.pending_content.lower())
        self.assertIn("[cccccccc]", st.pending_content)


    def test_clean_uncited_review_accepts_meta_clarification_and_contraction_abstentions(self):
        from app.agent.latency import (
            _evidence_matches_question_terms,
            looks_like_meta_or_clarification,
            maybe_review_native_plain_text,
            should_skip_abstention_synthesis,
        )
        from app.agent.state import AgentRuntime, ExecutionState
        from app.pipelines.config import ResolvedPipelineConfig
        from app.pipelines.resolver import resolve

        base = resolve("v2.59")
        released = resolve("v2.64")
        self.assertEqual(released.status, "released")
        self.assertFalse(base.agent_settings.clean_uncited_review)
        self.assertTrue(released.agent_settings.clean_uncited_review)

        # Leaked scratchpad lines must never bypass review.
        self.assertFalse(looks_like_meta_or_clarification(
            "The user's question is simply 'summary?' — Let me ask for clarification. Could you clarify?"
        ))
        self.assertTrue(looks_like_meta_or_clarification(
            "I can help you with questions about the texts. Just ask something specific."
        ))
        self.assertTrue(looks_like_meta_or_clarification(
            "Could you clarify what you'd like to know about?"
        ))
        # Uncited factual answers must still be nudged.
        self.assertFalse(looks_like_meta_or_clarification(
            "The story follows two investigators uncovering a decades-old crime."
        ))

        evidence = {"aaaaaaaa": {"id": "aaaaaaaa-0000-0000-0000-000000000000", "text": "Here is your date book."}}
        trace = [
            {"tool": "initial scene probe", "error": None, "result_ids": ["aaaaaaaa"]},
            {"tool": "index prefill", "error": None, "result_ids": ["aaaaaaaa"]},
        ]

        # Meta help reply accepted on Turn 1 and skips synthesis when flag is enabled.
        st_meta = ExecutionState(
            question="how can you help me?",
            asked="how can you help me?",
            collection="c",
            config=ResolvedPipelineConfig(),
            settings=AgentSettings(
                native_plain_text_answers=True,
                prefill_turn1_fastpath=True,
                skip_redundant_synthesis=True,
                skip_prefilled_abstention_synthesis=True,
                clean_uncited_review=True,
            ),
            started=0.0,
            turns=1,
            evidence=evidence,
            trace=list(trace),
            pending_content="I can help you with questions about these books. Just ask a specific question.",
        )
        self.assertTrue(maybe_review_native_plain_text(st_meta, AgentRuntime()))
        self.assertEqual(st_meta.route, "final")
        self.assertEqual(st_meta.nudges, 0)
        self.assertTrue(should_skip_abstention_synthesis(st_meta, st_meta.candidate_answer, [], "content", False))

        # Contraction abstention + stopword-clean term match skips synthesis when flag is enabled,
        # while legacy behavior (flag off) stays untouched.
        st_abstain = ExecutionState(
            question="What is your cutoff date?",
            asked="What is your cutoff date?",
            collection="c",
            config=ResolvedPipelineConfig(),
            settings=AgentSettings(
                native_plain_text_answers=True,
                prefill_turn1_fastpath=True,
                skip_redundant_synthesis=True,
                skip_prefilled_abstention_synthesis=True,
                clean_uncited_review=True,
            ),
            started=0.0,
            turns=1,
            evidence=evidence,
            trace=list(trace),
            pending_content="I'm sorry, but I can't answer that question; I don't have information about cutoff dates.",
        )
        self.assertFalse(_evidence_matches_question_terms(st_abstain))
        self.assertTrue(maybe_review_native_plain_text(st_abstain, AgentRuntime()))
        self.assertEqual(st_abstain.route, "final")
        self.assertEqual(st_abstain.nudges, 0)
        self.assertTrue(should_skip_abstention_synthesis(st_abstain, st_abstain.candidate_answer, [], "content", False))

        st_legacy = ExecutionState(
            question="What is your cutoff date?",
            asked="What is your cutoff date?",
            collection="c",
            config=ResolvedPipelineConfig(),
            settings=AgentSettings(
                native_plain_text_answers=True,
                prefill_turn1_fastpath=True,
                skip_redundant_synthesis=True,
                skip_prefilled_abstention_synthesis=True,
                clean_uncited_review=False,
            ),
            started=0.0,
            turns=1,
            evidence=evidence,
            trace=list(trace),
            pending_content="I'm sorry, but I can't answer that question; I don't have information about cutoff dates.",
        )
        self.assertTrue(_evidence_matches_question_terms(st_legacy))
        self.assertTrue(maybe_review_native_plain_text(st_legacy, AgentRuntime()))
        self.assertEqual(st_legacy.route, "decide")
        self.assertEqual(st_legacy.nudges, 1)

    def test_location_metadata_prefill_and_neighbour_tail_reading(self):
        from app.agent.latency import (
            _extract_location_cue,
            _format_numbered_paragraphs,
            _location_prefill_window,
            _tail_passage,
        )
        from app.agent.state import ExecutionState
        from app.agent.tools.reading import _read_passage_payload
        from app.pipelines.config import ResolvedPipelineConfig

        # Opt-in flags default to False on released v2.64, True on released v2.65, and validate booleans.
        released = resolve("v2.64")
        self.assertFalse(released.agent_settings.location_metadata_prefill)
        self.assertFalse(released.agent_settings.neighbour_tail_reading)
        promoted = resolve("v2.65")
        self.assertEqual(promoted.status, "released")
        self.assertFalse(promoted.derived)
        self.assertTrue(promoted.agent_settings.location_metadata_prefill)
        self.assertTrue(promoted.agent_settings.neighbour_tail_reading)
        self.assertEqual(resolve().version, "v2.65")
        derived = resolve("v2.64", {"location_metadata_prefill": True, "neighbour_tail_reading": True})
        self.assertTrue(derived.derived)
        self.assertTrue(derived.agent_settings.location_metadata_prefill)
        self.assertTrue(derived.agent_settings.neighbour_tail_reading)
        with self.assertRaises(ValueError):
            resolve("v2.64", {"location_metadata_prefill": "yes"})
        with self.assertRaises(ValueError):
            resolve("v2.64", {"neighbour_tail_reading": "yes"})

        # Corpus-agnostic location cue extraction requires both chapter/section and paragraph.
        self.assertEqual(_extract_location_cue("Who is she? CHAPTER 17 Wednesday, June 1 · Paragraph 217"), ("17", None, 217))
        self.assertEqual(_extract_location_cue("Who wrote this? Chapter 13, para. 15"), ("13", None, 15))
        self.assertEqual(_extract_location_cue("What happens in the Epilogue, p. 42?"), (None, "Epilogue", 42))
        self.assertIsNone(_extract_location_cue("Who is the protagonist's father?"))
        self.assertIsNone(_extract_location_cue("What happens in Chapter 17?"))

        # Metadata resolution disambiguates chapters across multiple documents in a corpus.
        sec_other = [
            {"id": "11111111-0000", "book": "Book One", "book_file": "b1", "section": "s17",
             "chapter": "CHAPTER 17 Other Date", "paragraph": 215, "paragraph_end": 220,
             "part": 1, "part_end": 1, "text": "Unrelated scene in book one."},
        ]
        prev_row = {
            "id": "22222222-0000", "book": "Book Two", "book_file": "b2", "section": "s17",
            "chapter": "CHAPTER 17 Target Date", "paragraph": 213, "paragraph_end": 216,
            "part": 1, "part_end": 1,
            "text": ("Earlier speaker line.\n" * 18) + "Final paragraph naming Clara right before the transition.",
        }
        target_row = {
            "id": "33333333-0000", "book": "Book Two", "book_file": "b2", "section": "s17",
            "chapter": "CHAPTER 17 Target Date", "paragraph": 217, "paragraph_end": 220,
            "part": 1, "part_end": 1,
            "text": "She smiled and asked about training.\nShe said it was daily.",
        }
        next_row = {
            "id": "44444444-0000", "book": "Book Two", "book_file": "b2", "section": "s17",
            "chapter": "CHAPTER 17 Target Date", "paragraph": 221, "paragraph_end": 222,
            "part": 1, "part_end": 1,
            "text": "He laughed at her reply.",
        }
        by_section = {("b1", "s17"): sec_other, ("b2", "s17"): [prev_row, target_row, next_row]}
        st = ExecutionState(
            question="who is the speaker? CHAPTER 17 Target Date · Paragraph 217",
            asked="who is the speaker? CHAPTER 17 Target Date · Paragraph 217",
            collection="c",
            config=ResolvedPipelineConfig(),
            settings=AgentSettings(location_metadata_prefill=True, neighbour_tail_reading=True, prune_unuseful_retrieval=True),
            started=0.0,
        )
        with patch("app.retrieval.passages.passage_access", side_effect=lambda _c, op, **kw: op([])), \
             patch("app.retrieval.passages.passage_lookup_tables", return_value=({}, {}, by_section, {})):
            triple = _location_prefill_window(st)
        self.assertIsNotNone(triple)
        assert triple is not None
        self.assertEqual(triple[0]["id"], "22222222-0000")
        self.assertEqual(triple[1]["id"], "33333333-0000")
        self.assertEqual(triple[2]["id"], "44444444-0000")

        # Preceding neighbour tail keeps the end of the passage (Clara) instead of truncating at 350 chars.
        tail = _tail_passage(prev_row, 120)
        self.assertIn("Clara", tail["text"])
        self.assertTrue(tail["text"].startswith("…"))

        numbered = _format_numbered_paragraphs(
            {"paragraph": 10, "paragraph_end": 11, "text": "First line.\nSecond line."}, 500
        )
        self.assertEqual(numbered, "p.10: First line.\np.11: Second line.")

        with patch("app.entity_cards.readers.selected_cards", return_value=None):
            off_state = ExecutionState(
                question=st.question, asked=st.asked, collection="c",
                config=ResolvedPipelineConfig(),
                settings=AgentSettings(neighbour_tail_reading=False, prune_unuseful_retrieval=True),
                started=0.0,
            )
            legacy_payload = _read_passage_payload(off_state, target_row, [prev_row, target_row, next_row], 350)
            self.assertNotIn("Clara", legacy_payload["neighbours"][0]["text"])
            tail_payload = _read_passage_payload(st, target_row, [prev_row, target_row, next_row], 350)
            self.assertIn("Clara", tail_payload["neighbours"][0]["text"])
            self.assertEqual(tail_payload["neighbours"][1]["text"], "He laughed at her reply.")


if __name__ == "__main__":
    unittest.main()
