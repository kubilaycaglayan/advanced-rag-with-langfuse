"""Leakage, evidence integrity and replay regressions for the offline experiment."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from scripts.distillation.dataset import split
from scripts.distillation.generate import samples, validate_reference
from scripts.distillation.holdout import Screen
from scripts.distillation.runtime import digest
from scripts.distillation.screen import filter_questions
from scripts.distillation.trajectories import clean, independent_batch, quality_error


class ReferenceGate(unittest.TestCase):
    def test_followup_source_plan_excludes_used_passages(self):
        texts = {str(i): "source text" for i in range(30)}
        pools = {"passage": [("", [str(i)]) for i in range(30)], "scene": [], "entity": []}
        excluded = {str(i) for i in range(15)}
        plan = list(samples(texts, pools, 10, 235, excluded))
        selected = [member for row in plan for member in row[3]]
        self.assertFalse(excluded.intersection(selected))
        self.assertEqual(len(selected), len(set(selected)))

    def test_typographic_quotes_preserve_words(self):
        row = {"question": "What did the visitor decide to do?", "kind": "lookup",
               "required_facts": ["The visitor returned home."],
               "quotes": ["I'd like to return to my own home"]}
        source = ["She said, “I’d like to return to my own home.”"]
        self.assertIsNone(validate_reference(row, source, ""))
        row["quotes"] = ["I'd like to go back to my own home"]
        self.assertEqual(validate_reference(row, source, ""), "unverified_quote")


class LeakageGate(unittest.TestCase):
    def test_split_keeps_the_full_trajectory_together(self):
        rows = [{"question": str(i), "corpus": str(i % 2), "kind": "lookup",
                 "messages": [{"role": "user", "content": str(i)}, {"role": "assistant"}]}
                for i in range(40)]
        folds = split(rows, 233)
        self.assertEqual(folds, split(rows, 233))
        self.assertEqual(len(folds["validation"]), 4)
        self.assertEqual({r["corpus"] for r in folds["validation"]}, {"0", "1"})
        self.assertCountEqual(folds["train"] + folds["validation"], rows)

    def test_normalized_match_similarity_boundary_and_duplicate(self):
        held = {"benchmark_count": 1, "required_count": 1,
                "questions": [{"id": "held", "question": "Where is the tower?"}]}
        held["sha256"] = digest(held)
        texts = ["WHERE is the ＴＯＷＥＲ!", "A paraphrase", "At the cutoff", "Another phrasing"]
        rows = [{"trace": str(i), "corpus": "sample", "kind": "lookup", "source": "scene",
                 "question": text} for i, text in enumerate(texts)]
        with TemporaryDirectory() as temp, patch("scripts.distillation.holdout.embedder") as model:
            path = Path(temp) / "holdout.json"
            path.write_text(json.dumps(held))
            model.return_value.encode.side_effect = [
                np.array([[1., 0.]]),
                np.array([[0., 1.], [0.96, 0.28], [0.8, 0.6], [0.8, 0.6]]),
            ]
            gate = Screen(path, SimpleNamespace(name="stub", revision="1"))
            checks, accepted = filter_questions(rows, gate)
            self.assertEqual([c["rejection"] for c in checks],
                             ["exact_match", "evaluation_similarity", None, "synthetic_similarity"])
            self.assertEqual(accepted, [rows[2]])
            held["questions"].clear()
            path.write_text(json.dumps(held))
            with self.assertRaises(ValueError):
                Screen(path, SimpleNamespace(name="stub", revision="1"))


class TeacherIntegrity(unittest.TestCase):
    def setUp(self):
        def search(key, name, query):
            return {"role": "assistant", "content": "Draft prose.", "tool_calls": [
                {"id": key, "function": {"name": name, "arguments": {"query": query}}}]}

        self.messages = [
            {"role": "user", "content": "Where is the tower near the bridge?"},
            search("one", "semantic_search", "tower"),
            {"role": "tool", "tool_call_id": "one", "content": "[aaaa1111] A pier."},
            search("two", "keyword_search", "bridge"),
            {"role": "tool", "tool_call_id": "two", "content": "[bbbb2222] On the pier."},
        ]
        tools = [{"function": {"name": name}} for name in ("semantic_search", "keyword_search")]
        self.turns = [{}, {}, {"purpose": "tool selection and answer",
                               "request": {"messages": self.messages, "tools": tools},
                               "response": {"message": {"content": "On the pier [bbbb2222][aaaa1111]."}}}]
        self.output = {"answer": "On the pier [E1][E2].", "citations": ["[E1]", "[E2]"],
                       "agent_trace": [], "passage_ids": ["bbbb2222", "aaaa1111"]}

    def test_prose_removed_only_from_copy_and_ids_restored_in_citation_order(self):
        example, error = clean(self.turns, self.output)
        self.assertIsNone(error)
        self.assertEqual(example["messages"][-1]["content"], "On the pier [bbbb2222][aaaa1111].")
        self.assertEqual(example["messages"][1]["content"], "")
        self.assertEqual(self.messages[1]["content"], "Draft prose.")
        batch = independent_batch(example)
        self.assertEqual(len(batch[0]["tool_calls"]), 2)
        self.assertEqual(batch[1], example["messages"][-1])
        example["messages"][3]["tool_calls"][0]["function"]["arguments"]["query"] = "pier"
        self.assertIsNone(independent_batch(example))

    def test_missing_and_mismatched_results_fail_closed(self):
        self.messages[2]["content"] = "A pier."
        self.assertEqual(clean(self.turns, self.output)[1], "unsupported_id")
        self.messages[2]["tool_call_id"] = "other"
        self.assertEqual(clean(self.turns, self.output)[1], "unpaired_result")

    def test_score_floor_and_explicit_abstention(self):
        scores = {"answer_correctness_v2": 0.9, "citation_support_v1": 1.0}
        self.assertIsNone(quality_error({"kind": "lookup"}, self.output, scores))
        scores["citation_support_v1"] = 0.5
        self.assertEqual(quality_error({"kind": "lookup"}, self.output, scores), "support")
        abstention = {"answer": "Insufficient evidence.", "citations": []}
        scores = {"answer_correctness_v2": 1.0, "citation_support_v1_status": "not_applicable"}
        self.assertIsNone(quality_error({"kind": "unanswerable"}, abstention, scores))
        abstention["answer"] = "The source texts do not contain this information."
        self.assertIsNone(quality_error({"kind": "unanswerable"}, abstention, scores))
        abstention["answer"] = 'The source texts do not contain any information about "Example Hall."'
        self.assertIsNone(quality_error({"kind": "unanswerable"}, abstention, scores))
        abstention["answer"] = 'The source texts contain information about "Example Hall."'
        self.assertEqual(quality_error({"kind": "unanswerable"}, abstention, scores), "unverified_abstention")
        abstention["answer"] = "The source texts do not contain this information."
        abstention["citations"] = ["unsupported"]
        self.assertEqual(quality_error({"kind": "unanswerable"}, abstention, scores), "unverified_abstention")
        self.assertEqual(quality_error({"kind": "lookup"}, abstention, scores), "support")
