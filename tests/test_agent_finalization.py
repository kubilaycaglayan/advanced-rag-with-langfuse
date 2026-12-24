"""Regression contracts for evidence completeness and terminal answer requests."""
from copy import deepcopy
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.agent import submission
from app.agent.latency import draft_budget_answer_with_mode
from app.agent.state import AgentRuntime, AgentSettings, ExecutionState
from app.pipelines.config import ResolvedPipelineConfig


def make_state(**overrides):
    settings = AgentSettings(**overrides)
    return ExecutionState(question="Who wrote the report?", collection="fixture",
                          config=ResolvedPipelineConfig(), settings=settings, started=0.0)


def passage(short, paragraph, ending):
    return {"id": short + "-0000", "book": "Source", "book_file": "source.epub",
            "chapter": "Section", "section": "one", "paragraph": paragraph,
            "text": "Background information. " * 60 + ending}


class CompleteFinalizationEvidence(unittest.TestCase):
    def test_released_synthesis_retains_legacy_evidence_limit(self):
        state = make_state(full_evidence_finalization=False)
        row = passage("aaaaaaaa", 1, "The final sentence identifies the author.")
        state.remember([row])
        with patch.object(submission, "_tracked_agent_chat", return_value={
                "message": {"content": "The author [aaaaaaaa]."}}) as chat:
            submission._synthesize(state)
        prompt = chat.call_args.args[1][-1]["content"]
        self.assertIn(row["text"][:900], prompt)
        self.assertNotIn("The final sentence identifies the author.", prompt)

    def test_synthesis_receives_complete_selected_passage(self):
        state = make_state(full_evidence_finalization=True)
        row = passage("aaaaaaaa", 1, "The final sentence identifies the report's author.")
        state.remember([row])
        with patch.object(submission, "_tracked_agent_chat", return_value={
                "message": {"content": "The author is identified [aaaaaaaa]."}}) as chat:
            answer, ids = submission._synthesize(state)
        prompt = chat.call_args.args[1][-1]["content"]
        self.assertIn(row["text"], prompt)
        self.assertIn("[aaaaaaaa] Source | Section | paragraph 1", prompt)
        self.assertEqual(ids, ["aaaaaaaa"])
        self.assertIn("[aaaaaaaa]", answer)
        self.assertIsNone(chat.call_args.args[2])

    def test_verifier_receives_complete_cited_passage_and_neighbors(self):
        state = make_state(full_evidence_finalization=True, verification_mode="always")
        rows = [passage("aaaaaaaa", 1, "Earlier context names the author."),
                passage("bbbbbbbb", 2, "The report credits the author here."),
                passage("cccccccc", 3, "Later context contradicts the proposed answer.")]
        state.remember([rows[1]])
        with patch.object(submission, "passage_index", return_value=({}, rows)), \
             patch.object(submission, "_run_access", side_effect=lambda **kw: kw["operation"]()), \
             patch.object(submission, "_tracked_agent_chat", return_value={
                 "message": {"content": '{"supported":false,"reason":"later contradiction"}'}}) as chat:
            result = submission._verify_submission(state, "The proposed author [bbbbbbbb].", ["bbbbbbbb"])
        prompt = chat.call_args.args[1][-1]["content"]
        for row in rows:
            self.assertIn(row["text"], prompt)
        self.assertEqual(result, (False, "later contradiction"))


class ToolFreeBudgetAnswer(unittest.TestCase):
    def test_provider_requests_do_not_advertise_tools(self):
        from app.models.agent import _agent_chat

        for provider, effort in (("ollama", "none"), ("openai", "none"), ("openai", "high")):
            with self.subTest(provider=provider, effort=effort):
                state = make_state(provider=provider, reasoning_effort=effort,
                                   budget_handoff_mode="preserve_cache", tool_free_budget_answer=True)
                state.messages = [{"role": "user", "content": state.question}]
                response = SimpleNamespace(ok=True, raise_for_status=lambda: None, json=lambda: {})
                runtime = AgentRuntime(tool_specs=[{"type": "function", "function": {
                    "name": "semantic_search", "parameters": {"type": "object"}}}])
                def chat(state, messages, tools, purpose, **kwargs):
                    return _agent_chat(messages, tools, state.settings, **kwargs)
                with patch("app.agent.latency._tracked_agent_chat", side_effect=chat), \
                     patch("app.models.agent.requests.post", return_value=response) as post, \
                     patch.dict(os.environ, {"OPENAI_API_KEY": "synthetic-only"}):
                    draft_budget_answer_with_mode(state, runtime)
                payload = post.call_args.kwargs["json"]
                self.assertNotIn("tools", payload)
                self.assertNotIn("tool_choice", payload)

    def test_empty_forced_reply_falls_back_to_complete_evidence_synthesis(self):
        state = make_state(budget_handoff_mode="preserve_cache", tool_free_budget_answer=True,
                           full_evidence_finalization=True)
        row = passage("aaaaaaaa", 1, "The final sentence identifies the author.")
        state.remember([row])
        with patch("app.agent.latency._tracked_agent_chat", return_value={"message": {}}) as forced, \
             patch.object(submission, "_tracked_agent_chat", return_value={
                 "message": {"content": "The author [aaaaaaaa]."}}) as synthesis:
            result = draft_budget_answer_with_mode(state, AgentRuntime())
        self.assertEqual(result, ("The author [aaaaaaaa].", ["aaaaaaaa"]))
        self.assertIsNone(forced.call_args.args[2])
        self.assertIsNone(synthesis.call_args.args[2])
        self.assertIn(row["text"], synthesis.call_args.args[1][-1]["content"])

    def test_forced_answer_omits_tools_and_preserves_history_and_citations(self):
        for native in (False, True):
            with self.subTest(native=native):
                state = make_state(budget_handoff_mode="preserve_cache",
                                   tool_free_budget_answer=True, native_plain_text_answers=native)
                state.remember([passage("aaaaaaaa", 1, "The report credits the author.")])
                state.messages = [{"role": "system", "content": "Use the evidence."},
                                  {"role": "user", "content": state.question}]
                original = deepcopy(state.messages)
                runtime = AgentRuntime(tool_specs=[{"type": "function", "function": {
                    "name": "semantic_search", "parameters": {"type": "object"}}}])
                with patch("app.agent.latency._tracked_agent_chat", return_value={
                        "message": {"content": "The author [aaaaaaaa] [deadbeef]."}}) as chat:
                    content, ids = draft_budget_answer_with_mode(state, runtime)
                self.assertIsNone(chat.call_args.args[2])
                self.assertEqual(chat.call_args.args[1][:-1], original)
                self.assertEqual(state.messages, original)
                self.assertEqual(chat.call_args.args[3], "forced answer")
                self.assertFalse(chat.call_args.kwargs["compact"])
                self.assertLessEqual(chat.call_args.kwargs["num_predict"], 550)
                self.assertEqual(ids, ["aaaaaaaa"])
                self.assertIn("[aaaaaaaa]", content)


if __name__ == "__main__":
    unittest.main()
