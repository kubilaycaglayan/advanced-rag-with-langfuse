import unittest
from types import SimpleNamespace

from app.agent.straightforward import is_straightforward_question
from app.agent.tools.submission import minimum_tool_calls


class StraightforwardQuestionHeuristic(unittest.TestCase):
    def test_direct_single_fact_questions_match(self):
        questions = (
            "What medical condition leaves Lisbeth Salander's former guardian, Holger Palmgren, hospitalized?",
            "What is the name of the girl with the dragon tattoo?",
            "Who is Salander's mother?",
            "Are there any police officers with nicknames?",
        )
        for question in questions:
            with self.subTest(question=question):
                self.assertTrue(is_straightforward_question(question))

    def test_multi_part_narrative_and_synthesis_questions_do_not_match(self):
        questions = (
            "Why did Salander go to Bjurman, and what happened afterward?",
            "What is the relationship between Berger and Mikael?",
            "How did Mikael solve the mystery?",
            "List all the names used in the books.",
            "Who is Salander's mother and where did she live?",
            "What happened to Richard Forbes?",
        )
        for question in questions:
            with self.subTest(question=question):
                self.assertFalse(is_straightforward_question(question))

    def test_relaxed_tool_floor_only_applies_to_matching_wording(self):
        settings = SimpleNamespace(min_tool_calls=4, straightforward_min_tool_calls=1)
        simple = SimpleNamespace(question="Who is Salander's mother?", settings=settings, speech_hint=None)
        complex_question = SimpleNamespace(question="Why did Salander leave, and what happened next?",
                                           settings=settings, speech_hint=None)
        self.assertEqual(minimum_tool_calls(simple), 1)
        self.assertEqual(minimum_tool_calls(complex_question), 4)


if __name__ == "__main__":
    unittest.main()
