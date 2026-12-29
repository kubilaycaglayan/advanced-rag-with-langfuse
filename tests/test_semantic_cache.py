"""Unit tests for corpus-agnostic semantic similarity engine and Redis answer cache."""
from __future__ import annotations

import fnmatch
import math
from unittest import TestCase
from unittest.mock import patch

from app.cache import answers as answer_cache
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

    def test_two_entity_subject_object_swap_rejected(self):
        a = similarity.parse_query("Did Elena Vance betray Tomas Lindholm?", self.lex)
        b = similarity.parse_query("Did Tomas Lindholm betray Elena Vance?", self.lex)
        ok, _reason = similarity.passes_hard_guards(a, b)
        self.assertFalse(ok)

    def test_passive_who_voice_reversal_rejected(self):
        passive_by_agent = similarity.parse_query("Who was arrested by Tomas Lindholm?", self.lex)
        active = similarity.parse_query("Who arrested Tomas Lindholm?", self.lex)
        stranded_by = similarity.parse_query("Who was Tomas Lindholm arrested by?", self.lex)
        self.assertFalse(similarity.passes_hard_guards(passive_by_agent, active)[0])
        self.assertFalse(similarity.passes_hard_guards(passive_by_agent, stranded_by)[0])

    def test_one_sided_relation_role_rejected_for_non_who_intents(self):
        a = similarity.parse_query("How did Elena Vance escape the house?", self.lex)
        b = similarity.parse_query("How did Elena Vance's father escape the house?", self.lex)
        c = similarity.parse_query("Did Martin Soren visit the archive?", self.lex)
        d = similarity.parse_query("Did Martin Soren's mother visit the archive?", self.lex)
        self.assertFalse(similarity.passes_hard_guards(a, b)[0])
        self.assertFalse(similarity.passes_hard_guards(c, d)[0])

    def test_standalone_ordinal_mismatch_rejected(self):
        a = similarity.parse_query("What happens in the first chapter?", self.lex)
        b = similarity.parse_query("What happens in the second chapter?", self.lex)
        c = similarity.parse_query("What happened during the 1st visit?", self.lex)
        d = similarity.parse_query("What happened during the 2nd visit?", self.lex)
        e = similarity.parse_query("What happened during the first visit?", self.lex)
        self.assertFalse(similarity.passes_hard_guards(a, b)[0])
        self.assertFalse(similarity.passes_hard_guards(c, d)[0])
        self.assertTrue(similarity.passes_hard_guards(c, e)[0])

    def test_equivalent_passive_and_active_object_who_still_allowed(self):
        passive_obj = similarity.parse_query("Who was arrested by Tomas Lindholm?", self.lex)
        aux_obj = similarity.parse_query("Who did Tomas Lindholm arrest?", self.lex)
        self.assertTrue(similarity.passes_hard_guards(passive_obj, aux_obj)[0])

    def test_pre_fix_serialized_signatures_remain_protected_and_compatible(self):
        # Pre-fix Redis entry had voice_pattern=None for passive who and empty numbers for "first chapter".
        legacy_passive = similarity.QuerySignature.from_dict({
            "v": 1,
            "surface": "who was arrested by tomas lindholm",
            "canonical_text": "who was arrested by tomas lindholm",
            "slotted_text": "who was arrested by person1",
            "entities": ["tomas lindholm"],
            "intent": "WHO_OR_NAME",
            "has_negation": False,
            "numbers": [],
            "voice_pattern": None,
            "relation_roles": [],
        })
        active = similarity.parse_query("Who arrested Tomas Lindholm?", self.lex)
        self.assertFalse(similarity.passes_hard_guards(legacy_passive, active)[0])

        legacy_chapter = similarity.QuerySignature.from_dict({
            "v": 1,
            "surface": "what happens in the first chapter",
            "canonical_text": "what happens in the first chapter",
            "slotted_text": "what happens in the first chapter",
            "entities": [],
            "intent": "WHAT",
            "has_negation": False,
            "numbers": [],
            "voice_pattern": None,
            "relation_roles": [],
        })
        second_chapter = similarity.parse_query("What happens in the second chapter?", self.lex)
        self.assertFalse(similarity.passes_hard_guards(legacy_chapter, second_chapter)[0])

        # Pre-fix Redis entry with legacy "first_book" token stays compatible with newly parsed "first book".
        legacy_book = similarity.QuerySignature.from_dict({
            "v": 1,
            "surface": "what happened in the first book",
            "canonical_text": "what happened in the first book",
            "slotted_text": "what happened in the first book",
            "entities": [],
            "intent": "WHAT",
            "has_negation": False,
            "numbers": ["first_book"],
            "voice_pattern": None,
            "relation_roles": [],
        })
        new_book = similarity.parse_query("What happened in the first book?", self.lex)
        self.assertTrue(similarity.passes_hard_guards(legacy_book, new_book)[0])


class FakeRedis:
    """In-memory Redis fake supporting string and hash commands used by answers.py."""

    def __init__(self):
        self.values: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}

    def get(self, key: str):
        return self.values.get(key)

    def mget(self, keys: list[str]):
        return [self.values.get(k) for k in keys]

    def set(self, key: str, value: str, ex=None):
        self.values[key] = str(value)
        return True

    def incr(self, key: str):
        nxt = int(self.values.get(key, "0")) + 1
        self.values[key] = str(nxt)
        return nxt

    def hget(self, key: str, field: str):
        return self.hashes.get(key, {}).get(field)

    def hset(self, key: str, field: str, value: str):
        self.hashes.setdefault(key, {})[field] = str(value)
        return 1

    def hdel(self, key: str, *fields: str):
        bucket = self.hashes.get(key)
        if not bucket:
            return 0
        removed = 0
        for f in fields:
            removed += int(bucket.pop(f, None) is not None)
        if not bucket:
            self.hashes.pop(key, None)
        return removed

    def hgetall(self, key: str):
        return dict(self.hashes.get(key, {}))

    def delete(self, *keys: str):
        removed = 0
        for key in keys:
            removed += int(self.values.pop(key, None) is not None)
            removed += int(self.hashes.pop(key, None) is not None)
        return removed

    def scan_iter(self, match: str = "*", count=None):
        all_keys = list(self.values.keys()) + list(self.hashes.keys())
        return iter(k for k in all_keys if fnmatch.fnmatchcase(k, match))


def _unit_vec(*coords: float) -> list[float]:
    norm = math.sqrt(sum(c * c for c in coords))
    return [c / norm for c in coords]


class SemanticAnswerCacheTests(TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.lex = _corpus_a_lexicon()
        answer_cache.clear_local_semantic_cache()
        self.redis_patch = patch.object(answer_cache, "_redis_client", return_value=self.redis)
        self.redis_patch.start()
        self.addCleanup(self.redis_patch.stop)
        self.addCleanup(answer_cache.clear_local_semantic_cache)

    def _scope(self, question: str, **overrides) -> dict:
        dims = {
            "project_id": "proj",
            "corpus_id": "corpus-a",
            "pipeline_version": "v2.59",
            "pipeline_fingerprint": "fp-1",
            "pipeline_id": "pipe-1",
            "corpus_checksum": "chk-1",
            "profile_id": "prof-a",
            "profile_identity": "prof-id-1",
            "prompt_identity": "prompt-id-1",
            "collection": "col-a",
            "question": question,
            "config": {"temperature": 0},
            "agent_settings": {"model": "model-a"},
        }
        dims.update(overrides)
        return answer_cache.identity(**dims)

    def _ctx(self, mode: str = "phase2a", *, vectors: dict[str, list[float]] | None = None,
             nli_scores: dict[tuple[str, str], float] | None = None, encode_calls: list[str] | None = None):
        vec_map = vectors or {}

        def encoder(slotted_text: str) -> list[float]:
            if encode_calls is not None:
                encode_calls.append(slotted_text)
            if slotted_text in vec_map:
                return vec_map[slotted_text]
            return _unit_vec(1.0, 0.0, 0.0)

        def nli_scorer(a: str, b: str) -> float:
            if nli_scores is None:
                return 0.0
            return nli_scores.get((a, b), nli_scores.get((b, a), 0.0))

        return similarity.SemanticContext(
            mode=mode,
            collection="col-a",
            corpus_id="corpus-a",
            embedding_model="test-embed",
            embedding_revision="rev1",
            lexicon=self.lex,
            encoder=encoder,
            nli_scorer=nli_scorer,
        )

    def test_tier0_surface_and_tier1_canonical_and_typo_hits(self):
        ctx = self._ctx("phase1")
        orig_scope = self._scope("What is the nickname of Tomas Lindholm?")
        payload = {"question": orig_scope["question"], "answer": "The Investigator [E1]", "citations": ["[E1]"]}
        self.assertTrue(answer_cache.store_approved(
            orig_scope, payload, trace_id="a" * 32, approval_source="correctness",
            correctness_score=0.95, semantic_context=ctx))

        # Tier 0: surface punctuation/case/polite wrapper
        match0: dict = {}
        hit_payload, status, src = answer_cache.lookup(
            self._scope("Can you please tell me what is the nickname of tomas lindholm"),
            semantic_context=ctx, match_out=match0)
        self.assertEqual((status, src, match0["match_type"]), ("hit", "a" * 32, "surface"))
        self.assertEqual(hit_payload["answer"], payload["answer"])

        # Tier 1: entity alias + 1-edit typo
        for variant in (
            "What is the nickname of Lindholm?",
            "What is the nickname of Tmoas?",
            "What is the nickname of Tomas Lnidholm?",
        ):
            match1: dict = {}
            hit_payload, status, src = answer_cache.lookup(
                self._scope(variant), semantic_context=ctx, match_out=match1)
            with self.subTest(variant=variant):
                self.assertEqual((status, src, match1["match_type"]), ("hit", "a" * 32, "canonical"))
                self.assertEqual(hit_payload["answer"], payload["answer"])

    def test_tier2_slotted_cosine_hit_and_guard_rejection_skips_encoding(self):
        encode_calls: list[str] = []
        vectors = {
            "what was the nickname of person1": _unit_vec(1.0, 0.0, 0.0),
            "what is person1 s nickname": _unit_vec(0.95, 0.31225, 0.0),  # cos = 0.95 >= 0.90
            "what job does person1 have": _unit_vec(0.4, 0.9165, 0.0),    # cos = 0.40 < 0.90
        }
        ctx = self._ctx("phase2a", vectors=vectors, encode_calls=encode_calls)
        orig_scope = self._scope("What was the nickname of Tomas?")
        payload = {"question": orig_scope["question"], "answer": "The Investigator [E1]", "citations": ["[E1]"]}
        answer_cache.store_approved(
            orig_scope, payload, trace_id="b" * 32, approval_source="correctness",
            correctness_score=0.98, semantic_context=ctx)
        encode_calls.clear()

        # Guard-failing query (different entity) must MISS without calling encoder!
        miss_match: dict = {}
        res = answer_cache.lookup(self._scope("What is Elena's nickname?"), semantic_context=ctx, match_out=miss_match)
        self.assertEqual(res[:2], (None, "miss"))
        self.assertEqual(encode_calls, [])

        # Guard-passing but low-cosine query encodes once and misses.
        res_low = answer_cache.lookup(self._scope("What job does Tomas have?"), semantic_context=ctx, match_out={})
        self.assertEqual(res_low[:2], (None, "miss"))
        self.assertEqual(len(encode_calls), 1)

        # Guard-passing + high-cosine paraphrase hits via semantic_slot.
        hit_match: dict = {}
        hit_payload, status, src = answer_cache.lookup(
            self._scope("What is Lindholm's nickname?"), semantic_context=ctx, match_out=hit_match)
        self.assertEqual((status, src, hit_match["match_type"]), ("hit", "b" * 32, "semantic_slot"))
        self.assertGreaterEqual(hit_match["slot_cos"], 0.90)
        self.assertEqual(hit_payload["answer"], payload["answer"])

    def test_guard_false_positive_pairs_miss_end_to_end_even_with_high_cosine(self):
        pairs = [
            ("Did Elena Vance betray Tomas Lindholm?", "Did Tomas Lindholm betray Elena Vance?"),
            ("Who was arrested by Tomas Lindholm?", "Who arrested Tomas Lindholm?"),
            ("How did Elena Vance escape the house?", "How did Elena Vance's father escape the house?"),
            ("What happens in the first chapter?", "What happens in the second chapter?"),
        ]
        # Return identical unit vectors for all slotted texts so only hard guards prevent a hit.
        ctx = self._ctx("phase2a")
        for idx, (cached_q, asked_q) in enumerate(pairs):
            with self.subTest(cached_q=cached_q, asked_q=asked_q):
                self.redis.values.clear()
                self.redis.hashes.clear()
                answer_cache.clear_local_semantic_cache()
                orig_scope = self._scope(cached_q)
                payload = {"question": cached_q, "answer": f"Answer {idx} [E1]", "citations": ["[E1]"]}
                answer_cache.store_approved(
                    orig_scope, payload, trace_id=f"{idx:032x}", approval_source="correctness",
                    correctness_score=0.98, semantic_context=ctx)
                res = answer_cache.lookup(self._scope(asked_q), semantic_context=ctx, match_out={})
                self.assertEqual(res[:2], (None, "miss"))

    def test_tier3_phase2b_shadow_vs_active(self):
        vectors = {
            "how does person1 die": _unit_vec(1.0, 0.0, 0.0),
            "how did person1 pass away": _unit_vec(0.80, 0.60, 0.0),  # cos = 0.80 in [0.72, 0.90)
        }
        nli_scores = {
            ("how does elena vance die", "how did elena vance pass away"): 0.88,
        }
        orig_scope = self._scope("How does Elena Vance die?")
        payload = {"question": orig_scope["question"], "answer": "In the storm [E1]", "citations": ["[E1]"]}
        ctx_shadow = self._ctx("phase2b_shadow", vectors=vectors, nli_scores=nli_scores)
        answer_cache.store_approved(
            orig_scope, payload, trace_id="c" * 32, approval_source="correctness",
            correctness_score=0.95, semantic_context=ctx_shadow)

        # Shadow mode logs shadow_hit but returns miss.
        shadow_match: dict = {}
        res_shadow = answer_cache.lookup(
            self._scope("How did Vance pass away?"), semantic_context=ctx_shadow, match_out=shadow_match)
        self.assertEqual(res_shadow[:2], (None, "miss"))
        self.assertTrue(shadow_match.get("shadow_hit"))
        self.assertEqual(shadow_match.get("shadow_nli_score"), 0.88)

        # Active phase2b serves the NLI-verified hit.
        ctx_active = self._ctx("phase2b", vectors=vectors, nli_scores=nli_scores)
        active_match: dict = {}
        hit_payload, status, src = answer_cache.lookup(
            self._scope("How did Vance pass away?"), semantic_context=ctx_active, match_out=active_match)
        self.assertEqual((status, src, active_match["match_type"]), ("hit", "c" * 32, "semantic_nli"))
        self.assertEqual(active_match["nli_score"], 0.88)
        self.assertEqual(hit_payload["answer"], payload["answer"])

    def test_scope_isolation_prevents_cross_pipeline_model_or_corpus_hits(self):
        ctx = self._ctx("phase2a")
        orig = self._scope("Who is Elena Vance?")
        payload = {"question": orig["question"], "answer": "Investigator [E1]", "citations": ["[E1]"]}
        answer_cache.store_approved(
            orig, payload, trace_id="d" * 32, approval_source="correctness",
            correctness_score=0.95, semantic_context=ctx)

        isolated_variants = [
            {"pipeline_version": "v2.51"},
            {"agent_settings": {"model": "model-b"}},
            {"collection": "col-b"},
            {"corpus_id": "corpus-b"},
            {"config": {"temperature": 0.2}},
        ]
        for overrides in isolated_variants:
            with self.subTest(overrides=overrides):
                res = answer_cache.lookup(self._scope("Who is Vance?", **overrides), semantic_context=ctx)
                self.assertEqual(res[:2], (None, "miss"))

    def test_lazy_backfill_indexes_preexisting_exact_entries_and_upgrades_phase1_to_phase2(self):
        # Store pre-existing entry WITHOUT semantic_context (simulates entries already in Redis).
        orig = self._scope("What was the nickname of Tomas?")
        payload = {"question": orig["question"], "answer": "The Investigator [E1]", "citations": ["[E1]"]}
        answer_cache.store_approved(
            orig, payload, trace_id="e" * 32, approval_source="correctness", correctness_score=0.95)

        # First lookup in phase1 triggers phase1 backfill and hits via canonical.
        ctx1 = self._ctx("phase1")
        m1: dict = {}
        hit1, status1, _ = answer_cache.lookup(self._scope("What was the nickname of Tmoas?"), semantic_context=ctx1, match_out=m1)
        self.assertEqual((status1, m1["match_type"]), ("hit", "canonical"))
        self.assertEqual(hit1["answer"], payload["answer"])

        # Switching to phase2a upgrades backfill to compute vectors and hits via semantic_slot.
        vectors = {
            "what was the nickname of person1": _unit_vec(1.0, 0.0, 0.0),
            "what is person1 s nickname": _unit_vec(0.96, 0.28, 0.0),
        }
        ctx2 = self._ctx("phase2a", vectors=vectors)
        m2: dict = {}
        hit2, status2, _ = answer_cache.lookup(self._scope("What is Lindholm's nickname?"), semantic_context=ctx2, match_out=m2)
        self.assertEqual((status2, m2["match_type"]), ("hit", "semantic_slot"))
        self.assertEqual(hit2["answer"], payload["answer"])

    def test_thumbs_down_on_semantic_hit_blocklists_pair_without_deleting_exact_answer(self):
        vectors = {
            "what was the nickname of person1": _unit_vec(1.0, 0.0, 0.0),
            "what is person1 s nickname": _unit_vec(0.96, 0.28, 0.0),
        }
        ctx = self._ctx("phase2a", vectors=vectors)
        orig_scope = self._scope("What was the nickname of Tomas?")
        payload = {"question": orig_scope["question"], "answer": "The Investigator [E1]", "citations": ["[E1]"]}
        answer_cache.store_approved(
            orig_scope, payload, trace_id="f" * 32, approval_source="correctness",
            correctness_score=0.99, semantic_context=ctx)

        para_scope = self._scope("What is Lindholm's nickname?")
        match_info: dict = {}
        hit_payload, status, src = answer_cache.lookup(para_scope, semantic_context=ctx, match_out=match_info)
        self.assertEqual((status, match_info["match_type"]), ("hit", "semantic_slot"))
        answer_cache.mark_served(
            trace_id="1" * 32, scope=para_scope, owner_id="browser-a",
            source_trace_id=src, match_info=match_info)

        # Thumbs-down on semantic hit blocklists only the (canonical_q, matched_cache_key) pair.
        fb = answer_cache.record_feedback(trace_id="1" * 32, owner_id="browser-a", helpful=False)
        self.assertEqual(fb, "blocklisted")

        # Paraphrase (and alias variants of it) now MISS.
        self.assertEqual(answer_cache.lookup(para_scope, semantic_context=ctx)[:2], (None, "miss"))
        self.assertEqual(answer_cache.lookup(self._scope("What is Tomas's nickname?"), semantic_context=ctx)[:2], (None, "miss"))

        # Original exact & canonical question STILL HITS its approved answer!
        exact_hit, exact_status, _ = answer_cache.lookup(orig_scope, semantic_context=ctx)
        self.assertEqual(exact_status, "hit")
        self.assertEqual(exact_hit["answer"], payload["answer"])

    def test_thumbs_down_on_canonical_hit_deletes_answer_and_secondary_indexes(self):
        ctx = self._ctx("phase2a")
        orig_scope = self._scope("Who is Elena Vance?")
        payload = {"question": orig_scope["question"], "answer": "Wrong answer [E1]", "citations": ["[E1]"]}
        answer_cache.store_approved(
            orig_scope, payload, trace_id="2" * 32, approval_source="correctness",
            correctness_score=0.99, semantic_context=ctx)

        alias_scope = self._scope("Who is Vance?")
        match_info: dict = {}
        _, status, src = answer_cache.lookup(alias_scope, semantic_context=ctx, match_out=match_info)
        self.assertEqual((status, match_info["match_type"]), ("hit", "canonical"))
        answer_cache.mark_served(
            trace_id="3" * 32, scope=alias_scope, owner_id="browser-a",
            source_trace_id=src, match_info=match_info)

        fb = answer_cache.record_feedback(trace_id="3" * 32, owner_id="browser-a", helpful=False)
        self.assertEqual(fb, "invalidated")
        self.assertEqual(answer_cache.lookup(orig_scope, semantic_context=ctx)[:2], (None, "miss"))
        self.assertEqual(answer_cache.lookup(alias_scope, semantic_context=ctx)[:2], (None, "miss"))

    def test_stage_and_thumbs_up_promotion_indexes_semantically_immediately(self):
        vectors = {
            "what was the nickname of person1": _unit_vec(1.0, 0.0, 0.0),
            "what is person1 s nickname": _unit_vec(0.95, 0.31225, 0.0),
        }
        ctx = self._ctx("phase2a", vectors=vectors)
        orig_scope = self._scope("What was the nickname of Tomas?")
        payload = {"question": orig_scope["question"], "answer": "The Investigator [E1]", "citations": ["[E1]"]}
        self.assertTrue(answer_cache.stage_candidate(
            orig_scope, payload, trace_id="4" * 32, owner_id="browser-a", semantic_context=ctx))
        self.assertEqual(answer_cache.record_feedback(trace_id="4" * 32, owner_id="browser-a", helpful=True), "promoted")

        match_info: dict = {}
        hit, status, src = answer_cache.lookup(
            self._scope("What is Lindholm's nickname?"), semantic_context=ctx, match_out=match_info)
        self.assertEqual((status, src, match_info["match_type"]), ("hit", "4" * 32, "semantic_slot"))
        self.assertEqual(hit["answer"], payload["answer"])

    def test_scoped_clear_removes_secondary_indexes_and_fail_open_on_encoder_error(self):
        ctx = self._ctx("phase2a")
        s1 = self._scope("Who is Elena Vance?")
        s2 = self._scope("Who is Tomas Lindholm?")
        p1 = {"question": s1["question"], "answer": "Elena [E1]", "citations": ["[E1]"]}
        p2 = {"question": s2["question"], "answer": "Tomas [E1]", "citations": ["[E1]"]}
        answer_cache.store_approved(s1, p1, trace_id="5" * 32, approval_source="thumbs_up", semantic_context=ctx)
        answer_cache.store_approved(s2, p2, trace_id="6" * 32, approval_source="thumbs_up", semantic_context=ctx)

        # Single-question clear unindexes only s1, keeping s2 active.
        deleted = answer_cache.clear(
            project_id="proj", selected_corpus_id="corpus-a",
            pipeline_version="v2.59", question="Who is Elena Vance?")
        self.assertEqual(deleted, 1)
        self.assertEqual(answer_cache.lookup(self._scope("Who is Vance?"), semantic_context=ctx)[:2], (None, "miss"))
        self.assertEqual(answer_cache.lookup(self._scope("Who is Lindholm?"), semantic_context=ctx)[1], "hit")

        # Pipeline-scoped clear removes remaining answer + all secondary keys.
        deleted2 = answer_cache.clear(
            project_id="proj", selected_corpus_id="corpus-a",
            pipeline_version="v2.59", question=None)
        self.assertEqual(deleted2, 1)
        self.assertEqual(self.redis.values, {})
        self.assertEqual(self.redis.hashes, {})

        # Fail-open when encoder raises during semantic lookup.
        def broken_encoder(_text: str):
            raise RuntimeError("encoder boom")

        broken_ctx = similarity.SemanticContext(
            mode="phase2a", lexicon=self.lex, encoder=broken_encoder)
        answer_cache.store_approved(s1, p1, trace_id="7" * 32, approval_source="thumbs_up", semantic_context=ctx)
        miss_match: dict = {}
        res = answer_cache.lookup(self._scope("Who is Elena Vance known as?"), semantic_context=broken_ctx, match_out=miss_match)
        self.assertEqual(res[:2], (None, "miss"))
        self.assertEqual(miss_match.get("semantic_error"), "RuntimeError")


class InteractiveSemanticCacheWiringTests(TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.lex = _corpus_a_lexicon()
        answer_cache.clear_local_semantic_cache()
        self.redis_patch = patch.object(answer_cache, "_redis_client", return_value=self.redis)
        self.redis_patch.start()
        self.addCleanup(self.redis_patch.stop)
        self.addCleanup(answer_cache.clear_local_semantic_cache)

    def test_interactive_run_ask_semantic_hit_records_telemetry_and_pair_blocklist(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from app.answering.cache_identity import answer_cache_identity
        from app.answering.interactive import _run_ask
        from app.api.schemas import AskRequest
        from app.pipelines.config import ResolvedPipelineConfig

        vectors = {
            "what was the nickname of person1": _unit_vec(1.0, 0.0, 0.0),
            "what is person1 s nickname": _unit_vec(0.95, 0.31225, 0.0),
        }
        ctx = similarity.SemanticContext(
            mode="phase2a",
            collection="col-a",
            corpus_id="corpus-a",
            embedding_model="test-embed",
            embedding_revision="rev1",
            lexicon=self.lex,
            encoder=lambda t: vectors.get(t, _unit_vec(0.0, 1.0, 0.0)),
        )
        resolved = SimpleNamespace(
            version="v2.59", derived=False, fingerprint="fp-1", pipeline_id="pipe-1",
            corpus_id="corpus-a", corpus_checksum="chk-1", profile_id="prof-a",
            profile_identity="prof-id-1", prompt_identity="prompt-id-1",
            version_fields={}, agent_settings=None, config=ResolvedPipelineConfig(),
            execution_backend="langgraph",
        )
        prepared = {"config": resolved.config, "collection": "col-a", "bundle": {},
                    "prompts": {}, "pipeline_id": resolved.pipeline_id, "resolved": resolved}
        orig_scope = answer_cache_identity("What was the nickname of Tomas?", resolved, "col-a")
        answer_cache.store_approved(
            orig_scope,
            {"question": "What was the nickname of Tomas?", "answer": "The Investigator [E1]", "citations": ["[E1]"]},
            trace_id="a" * 32, approval_source="correctness", correctness_score=0.98,
            semantic_context=ctx,
        )

        recorded_spans: list[dict] = []
        client = SimpleNamespace(get_current_trace_id=lambda: "b" * 32)
        with patch("app.answering.interactive.trace_scope", return_value=nullcontext()), \
             patch("app.answering.interactive.observation", return_value=nullcontext(None)), \
             patch("app.answering.interactive.update_observation"), \
             patch("app.answering.interactive.langfuse_enabled", return_value=True), \
             patch("app.answering.interactive.get_client", return_value=client), \
             patch("app.answering.interactive.build_semantic_context", return_value=ctx), \
             patch("app.answering.interactive.record_cache_lookup",
                   side_effect=lambda *a, **kw: recorded_spans.append(kw)), \
             patch("app.answering.interactive.run_resolved_pipeline") as run_pipeline:
            result = _run_ask(AskRequest(question="What is Lindholm's nickname?", user_id="browser-1"), prepared)

        run_pipeline.assert_not_called()
        self.assertEqual(result["answer_cache_status"], "hit")
        self.assertEqual(result["cache_match_type"], "semantic_slot")
        self.assertEqual(result["answer"], "The Investigator [E1]")
        extra = recorded_spans[0]["extra_metadata"]
        self.assertEqual(extra["cache_match_type"], "semantic_slot")
        self.assertEqual(extra["cache_matched_question"], "What was the nickname of Tomas?")
        self.assertGreaterEqual(extra["cache_slot_cos"], 0.90)

        # Thumbs-down on this semantic hit blocklists the pair without erasing the original cached answer.
        fb_status = answer_cache.record_feedback(trace_id="b" * 32, owner_id="browser-1", helpful=False)
        self.assertEqual(fb_status, "blocklisted")
        self.assertEqual(
            answer_cache.lookup(answer_cache_identity("What is Lindholm's nickname?", resolved, "col-a"),
                                semantic_context=ctx)[:2],
            (None, "miss"),
        )
        self.assertEqual(answer_cache.lookup(orig_scope, semantic_context=ctx)[1], "hit")
