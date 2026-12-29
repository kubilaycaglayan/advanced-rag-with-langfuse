"""Unit tests for corpus-agnostic semantic similarity engine and guard logic."""
from __future__ import annotations

from unittest import TestCase
from unittest.mock import patch

from app.cache import similarity


def _corpus_a_lexicon() -> similarity.CorpusLexicon:
    """Synthetic corpus A with shared family surnames, dominant protagonist, and lowercase trap word."""
    entities = [
        {"id": "p1", "label": "Elena Vance", "class": "person"},
        {"id": "p2", "label": "Clara Vance", "class": "person"},
        {"id": "p3", "label": "Tomas Lindholm", "class": "person"},
        {"id": "p4", "label": "Henrik Soren", "class": "person"},
        {"id": "p5", "label": "Martin Soren", "class": "person"},
        {"id": "o1", "label": "Northern Chronicle", "class": "organization"},
    ]
    # Elena Vance dominates the surname "Vance" (>=15 mentions, >=70% share);
    # "linden" appears as a lowercase common word >=2 times to test lowercase-vocab typo protection.
    texts = (
        ["Elena Vance investigated the Northern Chronicle archive with Tomas Lindholm."] * 20
        + ["Clara Vance appeared briefly in a letter."] * 2
        + ["The village stood near the linden trees. Under the linden shade they spoke."]
    )
    return similarity.build_lexicon(entities=entities, texts=texts)


def _corpus_b_lexicon() -> similarity.CorpusLexicon:
    """Synthetic corpus B with 3-part name, honorifics, and shared surname."""
    entities = [
        {"id": "b1", "label": "Victor Alden", "class": "person"},
        {"id": "b2", "label": "Arthur James Mercer", "class": "person"},
        {"id": "b3", "label": "Marcus Hale", "class": "person"},
        {"id": "b4", "label": "Lucius Hale", "class": "person"},
    ]
    texts = ["Doctor Victor Alden met Arthur James Mercer and Marcus Hale at the station."] * 5
    return similarity.build_lexicon(entities=entities, texts=texts)


class SemanticModeConfigTests(TestCase):
    def test_mode_defaults_to_phase2a_and_rejects_invalid_mode_safely(self):
        with patch.dict("os.environ", {}, clear=False):
            with patch.dict("os.environ", {"ANSWER_CACHE_SEMANTIC_MODE": ""}):
                self.assertEqual(similarity.semantic_mode(), "phase2a")
        for valid in ("off", "phase1", "phase2a", "phase2b_shadow", "phase2b"):
            with patch.dict("os.environ", {"ANSWER_CACHE_SEMANTIC_MODE": valid}):
                self.assertEqual(similarity.semantic_mode(), valid)
        with patch.dict("os.environ", {"ANSWER_CACHE_SEMANTIC_MODE": "invalid-mode"}):
            self.assertEqual(similarity.semantic_mode(), "off")


class LexiconAndParsingTests(TestCase):
    def setUp(self):
        self.lex_a = _corpus_a_lexicon()
        self.lex_b = _corpus_b_lexicon()

    def test_surface_normalization_and_polite_wrappers(self):
        s1 = similarity.parse_query("Who is Vance?", self.lex_a)
        s2 = similarity.parse_query("  who is vance  ", self.lex_a)
        s3 = similarity.parse_query("Can you please tell me who is Vance?", self.lex_a)
        self.assertEqual(s1.surface, s2.surface)
        self.assertEqual(s1.surface, s3.surface)

    def test_entity_alias_and_dominant_surname_canonicalization(self):
        full = similarity.parse_query("Who is Elena Vance?", self.lex_a)
        first = similarity.parse_query("Who is Elena?", self.lex_a)
        last = similarity.parse_query("Who is Vance?", self.lex_a)
        other = similarity.parse_query("Who is Clara Vance?", self.lex_a)

        self.assertEqual(full.canonical_text, "who is elena vance")
        self.assertEqual(first.canonical_text, full.canonical_text)
        self.assertEqual(last.canonical_text, full.canonical_text)
        self.assertEqual(full.entities, frozenset({"elena vance"}))
        self.assertEqual(other.entities, frozenset({"clara vance"}))
        self.assertNotEqual(other.canonical_text, full.canonical_text)

    def test_one_edit_entity_typo_and_adjacent_token_merge(self):
        base = similarity.parse_query("What is the nickname of Tomas Lindholm?", self.lex_a)
        first_typo = similarity.parse_query("What is the nickname of Tmoas?", self.lex_a)
        surname_only = similarity.parse_query("What is the nickname of Lindholm", self.lex_a)
        full_with_first_typo = similarity.parse_query("What is the nickname of Tmoas Lindholm?", self.lex_a)
        full_with_last_typo = similarity.parse_query("What is the nickname of Tomas Lnidholm?", self.lex_a)

        self.assertEqual(first_typo.canonical_text, base.canonical_text)
        self.assertEqual(surname_only.canonical_text, base.canonical_text)
        self.assertEqual(full_with_first_typo.canonical_text, base.canonical_text)
        self.assertEqual(full_with_last_typo.canonical_text, base.canonical_text)

    def test_lowercase_vocab_blocks_common_word_typo_hijack(self):
        # "linden" is a real lowercase word in corpus A (distance 1 from nothing here, let's also check "vanced" vs "vance" / "linden" vs "lindholm")
        # Add an explicit word 1 edit from "vance": "dance" in lowercase vocab.
        lex = similarity.build_lexicon(
            entities=[{"id": "p1", "label": "Elena Vance", "class": "person"}],
            texts=["Elena Vance danced at the dance hall. The dance lasted hours."] * 20,
        )
        sig = similarity.parse_query("What dance was Tomas at?", lex)
        self.assertEqual(sig.entities, frozenset())
        self.assertIn("dance", sig.canonical_text)
        self.assertNotIn("elena vance", sig.canonical_text)

    def test_second_corpus_three_part_name_honorific_and_ambiguous_surname(self):
        dr_first = similarity.parse_query("Who is Doctor Victor?", self.lex_b)
        dr_last = similarity.parse_query("Who is Dr. Alden?", self.lex_b)
        plain = similarity.parse_query("Who is Victor Alden?", self.lex_b)
        self.assertEqual(dr_first.canonical_text, plain.canonical_text)
        self.assertEqual(dr_last.canonical_text, plain.canonical_text)

        short_3part = similarity.parse_query("Who is Arthur Mercer?", self.lex_b)
        full_3part = similarity.parse_query("Who is Arthur James Mercer?", self.lex_b)
        surname_3part = similarity.parse_query("Who is Mercer?", self.lex_b)
        typo_3part = similarity.parse_query("Who is Arthur Mrecer?", self.lex_b)
        self.assertEqual(short_3part.canonical_text, full_3part.canonical_text)
        self.assertEqual(surname_3part.canonical_text, full_3part.canonical_text)
        self.assertEqual(typo_3part.canonical_text, full_3part.canonical_text)

        # Shared non-dominant surname "Hale" must NOT collapse Marcus Hale and Lucius Hale
        m_hale = similarity.parse_query("Who is Marcus Hale?", self.lex_b)
        l_hale = similarity.parse_query("Who is Lucius Hale?", self.lex_b)
        self.assertEqual(m_hale.entities, frozenset({"marcus hale"}))
        self.assertEqual(l_hale.entities, frozenset({"lucius hale"}))
        self.assertNotEqual(m_hale.canonical_text, l_hale.canonical_text)

    def test_slotted_text_uses_sorted_neutral_slots(self):
        a = similarity.parse_query("Did Elena and Tomas meet?", self.lex_a)
        b = similarity.parse_query("Did Tomas Lindholm and Elena Vance meet?", self.lex_a)
        self.assertEqual(a.entities, b.entities)
        self.assertEqual(a.slotted_text, "did person1 and person2 meet")
        self.assertEqual(b.slotted_text, "did person2 and person1 meet")

    def test_signature_serialization_roundtrip(self):
        sig = similarity.parse_query("Why didn't Elena Vance visit the first book's house in 1998?", self.lex_a)
        restored = similarity.QuerySignature.from_dict(sig.to_dict(), raw=sig.raw)
        self.assertEqual(restored, sig)


class HardGuardTests(TestCase):
    def setUp(self):
        self.lex = _corpus_a_lexicon()

    def test_entity_mismatch_rejected(self):
        a = similarity.parse_query("Who is Henrik Soren?", self.lex)
        b = similarity.parse_query("Who is Martin Soren?", self.lex)
        ok, reason = similarity.passes_hard_guards(a, b)
        self.assertFalse(ok)
        self.assertEqual(reason, "entity_mismatch")

    def test_intent_mismatch_rejected(self):
        a = similarity.parse_query("Why did Elena leave?", self.lex)
        b = similarity.parse_query("Did Elena leave?", self.lex)
        ok, reason = similarity.passes_hard_guards(a, b)
        self.assertFalse(ok)
        self.assertTrue(reason.startswith("intent_mismatch"))

    def test_polarity_mismatch_rejected(self):
        a = similarity.parse_query("Did Elena call the police?", self.lex)
        b = similarity.parse_query("Didn't Elena call the police?", self.lex)
        c = similarity.parse_query("Did Elena not call the police?", self.lex)
        ok, reason = similarity.passes_hard_guards(a, b)
        self.assertFalse(ok)
        self.assertEqual(reason, "polarity_mismatch")
        self.assertEqual(b.intent, "YES_NO")
        self.assertTrue(b.has_negation)
        self.assertTrue(similarity.passes_hard_guards(b, c)[0])

    def test_number_and_ordinal_mismatch_rejected(self):
        a = similarity.parse_query("What happened in the first book?", self.lex)
        b = similarity.parse_query("What happened in the second book?", self.lex)
        ok, reason = similarity.passes_hard_guards(a, b)
        self.assertFalse(ok)
        self.assertEqual(reason, "number_or_ordinal_mismatch")

    def test_voice_reversal_rejected(self):
        a = similarity.parse_query("Who killed Martin Soren?", self.lex)
        b = similarity.parse_query("Who did Martin Soren kill?", self.lex)
        ok, reason = similarity.passes_hard_guards(a, b)
        self.assertFalse(ok)
        self.assertEqual(reason, "voice_reversal")

    def test_kinship_role_mismatch_rejected_for_who_and_other_intents(self):
        a = similarity.parse_query("Who is Elena Vance?", self.lex)
        b = similarity.parse_query("Who is Elena Vance's father?", self.lex)
        c = similarity.parse_query("Who is Elena Vance's mother?", self.lex)
        self.assertFalse(similarity.passes_hard_guards(a, b)[0])
        self.assertFalse(similarity.passes_hard_guards(b, c)[0])

    def test_paraphrase_with_matching_structure_passes_guards(self):
        a = similarity.parse_query("What was the nickname of Tomas?", self.lex)
        b = similarity.parse_query("What is Lindholm's nickname?", self.lex)
        ok, reason = similarity.passes_hard_guards(a, b)
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")
