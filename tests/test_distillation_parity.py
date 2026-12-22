"""Protocol regressions for the required local export gate."""
import unittest
from copy import deepcopy

from scripts.distillation.cases import choose
from scripts.distillation.parity import functions, parse_torch, protocol

TOOL = {"type": "function", "function": {"name": "search", "parameters": {
    "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}
CALL = {"function": {"name": "search", "arguments": {"query": "blue"}}}


class ExportGate(unittest.TestCase):
    def setUp(self):
        self.case = {"tools": [deepcopy(TOOL)], "messages": [{"role": "user", "content": "Blue [aaaaaaaa]."}],
                     "expected": {"tool_calls": [deepcopy(CALL)]}}

    def test_tool_calls_require_zero_prose_and_valid_arguments(self):
        text = '<tool_call>\n{"name": "search", "arguments": {"query": "blue"}}\n</tool_call>'
        self.assertIsNone(protocol(self.case, parse_torch(text)))
        self.assertEqual(protocol(self.case, parse_torch("Searching now. " + text)),
                         "missing_calls_or_pretool_prose")
        message = parse_torch(text)
        message["tool_calls"][0]["function"]["arguments"]["query"] = 3
        self.assertEqual(protocol(self.case, message), "invalid_arguments")
        message["tool_calls"][0]["function"]["name"] = "unknown"
        self.assertEqual(protocol(self.case, message), "unknown_tool")
        message["tool_calls"] = "invalid"
        self.assertEqual(protocol(self.case, message), "invalid_call_list")

    def test_final_requires_known_inline_ids_and_no_thinking(self):
        self.case["expected"] = {"content": "Blue [aaaaaaaa]."}
        self.assertIsNone(protocol(self.case, {"content": "Blue [aaaaaaaa]."}))
        self.assertEqual(protocol(self.case, {"content": "Blue [bbbbbbbb]."}), "missing_or_unknown_citation")
        self.assertEqual(protocol(self.case, {"content": "Blue [E1]."}), "invalid_final_answer")
        self.assertEqual(protocol(self.case, {"content": "<think>hidden</think> Blue [aaaaaaaa]."}), "protocol_leak")

    def test_parallel_case_requires_a_batch(self):
        self.case["case"] = "parallel_tools"
        self.assertEqual(protocol(self.case, {"content": "", "tool_calls": [deepcopy(CALL)]}),
                         "missing_parallel_calls")
        self.assertIsNone(protocol(self.case, {"content": "", "tool_calls": [deepcopy(CALL), deepcopy(CALL)]}))

    def test_backend_comparison_ignores_metadata_but_preserves_arguments(self):
        torch = {"tool_calls": [deepcopy(CALL)]}
        ollama = deepcopy(torch)
        ollama["tool_calls"][0]["id"] = "transport-id"
        ollama["tool_calls"][0]["function"]["index"] = 0
        self.assertEqual(functions(torch), functions(ollama))
        ollama["tool_calls"][0]["function"]["arguments"]["query"] = "different"
        self.assertNotEqual(functions(torch), functions(ollama))

    def test_frozen_cases_use_validation_and_cover_both_corpora(self):
        def row(trace, corpus, calls):
            messages = [{"role": "user", "content": "Source [aaaaaaaa]."}]
            for batch in calls:
                messages.extend([{"role": "assistant", "content": "", "tool_calls": deepcopy(batch)},
                                 {"role": "tool", "content": "Source [aaaaaaaa]."}])
            messages.append({"role": "assistant", "content": "Blue [aaaaaaaa]."})
            return {"teacher_trace": trace, "corpus": corpus, "messages": messages, "tools": [deepcopy(TOOL)]}
        validation = [row("a", "one", [[CALL]]), row("b", "two", [[CALL, CALL]]),
                      row("c", "one", [[CALL], [CALL]]), row("d", "one", []), row("e", "two", [])]
        data = {"train": [row("training", "one", [[CALL]])], "validation": validation}
        original = deepcopy(data)
        cases = choose(data)
        self.assertEqual(cases, choose(data))
        self.assertEqual(data, original)
        self.assertEqual(len(cases), 5)
        self.assertEqual(sum(bool(c["expected"].get("tool_calls")) for c in cases), 3)
        self.assertNotIn("training", {c["teacher_trace"] for c in cases})
        self.assertEqual({c["corpus"] for c in cases[-2:]}, {"one", "two"})
        single = deepcopy(data)
        for row in single["validation"]:
            row["corpus"] = "one"
        selected = choose(single)
        self.assertEqual(len(selected), 5)
        self.assertEqual({c["corpus"] for c in selected}, {"one"})
        self.assertEqual(len({c["teacher_trace"] for c in selected}), 5)
