"""Offline unit tests for opt-in Teacher-Generated RAG pipeline wiring."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.indexing.scenes import scene_collection
from app.pipelines.config import ResolvedPipelineConfig
from app.pipelines.resolver import resolve
from app.retrieval.teacher_indexes import (
    resolve_teacher_entities,
    teacher_entity_prefill_bundle,
    teacher_events_prefill_bundle,
    teacher_hierarchy_prefill_bundle,
)


def _fake_v2_data():
    entities = {
        "ent_sora": {"id": "ent_sora", "label": "Sora Lin", "class": "person", "mention_evidence": ["ev1", "ev2"]},
        "ent_kael": {"id": "ent_kael", "label": "Kael Lin", "class": "person", "mention_evidence": ["ev3"]},
        "ent_orin": {"id": "ent_orin", "label": "Orin Vance", "class": "person", "mention_evidence": ["ev4"]},
    }
    evidence = {
        "ev1": {"id": "ev1", "passage_id": "11111111-0000-0000-0000-000000000001", "quote": "Sora Lin arrived."},
        "ev2": {"id": "ev2", "passage_id": "22222222-0000-0000-0000-000000000002", "quote": "Called Ferry Ghost."},
        "ev3": {"id": "ev3", "passage_id": "33333333-0000-0000-0000-000000000003", "quote": "Kael lent her passport."},
        "ev4": {"id": "ev4", "passage_id": "44444444-0000-0000-0000-000000000004", "quote": "Captain Orin ran aground."},
    }
    claims = {
        "c1": {
            "id": "c1", "kind": "property", "subject": "ent_sora", "object": None,
            "predicate": "has_property", "property": "biography",
            "value": "Sora Lin fled to the southern harbor using Kael Lin's passport.",
            "unit": None, "time": None, "negated": False,
            "support_assessment": {"status": "supported", "reason": ""},
            "support": ["ev1"], "context_passage_ids": [], "extraction_context": [],
        },
        "c2": {
            "id": "c2", "kind": "property", "subject": "ent_sora", "object": None,
            "predicate": "has_property", "property": "nickname",
            "value": "Ferry Ghost",
            "unit": None, "time": None, "negated": False,
            "support_assessment": {"status": "supported", "reason": "harbor nickname"},
            "support": ["ev2"], "context_passage_ids": [], "extraction_context": [],
        },
        "c3": {
            "id": "c3", "kind": "relationship", "subject": "ent_sora", "object": "ent_kael",
            "predicate": "cousin", "property": "role", "value": "cousin who helped her escape",
            "unit": None, "time": {"text": "1966 escape", "certainty": "explicit"}, "negated": False,
            "support_assessment": {"status": "supported", "reason": ""},
            "support": ["ev3"], "context_passage_ids": [], "extraction_context": [],
        },
        "c4": {
            "id": "c4", "kind": "property", "subject": "ent_orin", "object": None,
            "predicate": "has_property", "property": "death",
            "value": "Captain Orin died in an accidental storm.",
            "unit": None, "time": None, "negated": True,
            "support_assessment": {"status": "supported", "reason": "Orin deliberately drove his skiff into the breakwater."},
            "support": ["ev4"], "context_passage_ids": [], "extraction_context": [],
        },
    }
    cards = [
        {"key": "ent_sora", "name": "Sora Lin", "types": ["person"], "mentions": 10, "members": ["11111111-0000-0000-0000-000000000001", "22222222-0000-0000-0000-000000000002"], "claim_ids": ["c1", "c2", "c3"], "aliases": ["Ferry Ghost"]},
        {"key": "ent_kael", "name": "Kael Lin", "types": ["person"], "mentions": 5, "members": ["33333333-0000-0000-0000-000000000003"], "claim_ids": ["c3"], "aliases": []},
        {"key": "ent_orin", "name": "Orin Vance", "types": ["person"], "mentions": 4, "members": ["44444444-0000-0000-0000-000000000004"], "claim_ids": ["c4"], "aliases": ["Captain Orin"]},
    ]
    return {
        "format": "entity-claims-v2",
        "entities": entities,
        "evidence": evidence,
        "claims": claims,
        "cards": cards,
        "cards_by_id": {c["key"]: c for c in cards},
        "mentions": {c["key"]: c["mentions"] for c in cards},
        "names_index": {
            "sora lin": ["ent_sora"],
            "ferry ghost": ["ent_sora"],
            "kael lin": ["ent_kael"],
            "orin vance": ["ent_orin"],
            "captain orin": ["ent_orin"],
        },
    }


class _DummyState:
    def __init__(self, question: str, config: ResolvedPipelineConfig):
        self.question = question
        self.config = config
        self.collection = "harbor_col"
        self.remembered: list[dict] = []

    def remember(self, rows, query=None):
        self.remembered.extend(rows)


class TeacherRagWiringTests(unittest.TestCase):
    def test_v234_default_unchanged_and_opt_in_scene_override_works(self):
        base = resolve("v2.34")
        self.assertFalse(base.agent_settings.teacher_entity_prefill)
        self.assertFalse(base.agent_settings.teacher_events_prefill)
        self.assertFalse(base.agent_settings.teacher_hierarchy_prefill)
        self.assertNotIn("scene_collection_override", base.config.manifest())
        self.assertNotIn("teacher_events_path", base.config.manifest())
        self.assertNotIn("teacher_hierarchy_path", base.config.manifest())

        override_cfg = ResolvedPipelineConfig(scene_collection_override="harbor_col_teacher_scenes_1234567890ab")
        self.assertEqual(scene_collection("harbor_col", override_cfg), "harbor_col_teacher_scenes_1234567890ab")

        derived = resolve("v2.34", {
            "scene_collection_override": "harbor_col_teacher_scenes_1234567890ab",
            "teacher_entity_prefill": True,
            "teacher_events_prefill": True,
            "teacher_hierarchy_prefill": True,
        })
        self.assertTrue(derived.derived)
        self.assertTrue(derived.agent_settings.teacher_entity_prefill)
        self.assertEqual(derived.config.scene_collection_override, "harbor_col_teacher_scenes_1234567890ab")

    def test_entity_anchor_resolution_alias_and_typo_recovery(self):
        data = _fake_v2_data()
        # Exact alias lookup ("Ferry Ghost" -> Sora Lin)
        self.assertEqual(resolve_teacher_entities("Who is Ferry Ghost?", data), ["ent_sora"])
        # Typo recovery ("Orinn" -> Orin Vance)
        self.assertEqual(resolve_teacher_entities("How did Orinn really die?", data), ["ent_orin"])
        # Two-person connection ("Sora" and "Kael")
        res = resolve_teacher_entities("What is the relationship between Sora and Kael?", data)
        self.assertIn("ent_sora", res)
        self.assertIn("ent_kael", res)

    def test_teacher_entity_events_and_hierarchy_prefill_bundles(self):
        fake_passages = [
            {"id": "11111111-0000-0000-0000-000000000001", "book": "Harbor Notes", "chapter": "Ch 1", "text": "Sora Lin fled south."},
            {"id": "22222222-0000-0000-0000-000000000002", "book": "Harbor Notes", "chapter": "Ch 2", "text": "Everyone called her Ferry Ghost."},
            {"id": "33333333-0000-0000-0000-000000000003", "book": "Harbor Notes", "chapter": "Ch 3", "text": "Kael lent Sora her passport."},
            {"id": "44444444-0000-0000-0000-000000000004", "book": "Harbor Notes", "chapter": "Ch 4", "text": "Orin drove his skiff into the breakwater."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ev_path = Path(tmp) / "events.json"
            ev_path.write_text(json.dumps([
                {"fact": "Sora Lin escapes the harbor using Kael Lin's passport.", "people": ["Sora Lin", "Kael Lin"], "members": ["33333333-0000-0000-0000-000000000003"]},
                {"fact": "Captain Orin deliberately drives his skiff into the breakwater.", "people": ["Orin Vance"], "members": ["44444444-0000-0000-0000-000000000004"]},
            ]), encoding="utf-8")
            h_path = Path(tmp) / "hierarchy.json"
            h_path.write_text(json.dumps({
                "corpus_main_plotline": {"title": "Harbor Mystery", "summary": "Sora uncovers the ledger.", "members": ["11111111-0000-0000-0000-000000000001"]},
                "corpus_reversals": [{
                    "title": "Orin's death",
                    "premise": "Locals believed Captain Orin died in an accidental storm.",
                    "reality": "Orin deliberately drove his skiff into the breakwater.",
                    "resolution_members": ["44444444-0000-0000-0000-000000000004"],
                }],
                "documents": [{
                    "id": "doc1", "title": "Harbor Notes",
                    "summary": "Sora Lin investigates the missing ledger and flees south with Kael's help.",
                    "members": ["11111111-0000-0000-0000-000000000001"],
                    "chapters": [],
                }],
            }), encoding="utf-8")

            cfg = ResolvedPipelineConfig(teacher_events_path=str(ev_path), teacher_hierarchy_path=str(h_path))
            with patch("app.retrieval.teacher_indexes.selected_cards", return_value=_fake_v2_data()), patch(
                "app.retrieval.teacher_indexes.passage_access",
                side_effect=lambda _col, fn, **_kw: fn(fake_passages),
            ), patch("app.retrieval.teacher_indexes.remember_support"):
                st_ent = _DummyState("What nicknames did Sora Lin use?", cfg)
                ent_res = teacher_entity_prefill_bundle(st_ent)
                self.assertTrue(any("Ferry Ghost" in line for line in ent_res["lines"]))
                self.assertTrue(ent_res["passages"])

                st_ev = _DummyState("How did Captain Orin die?", cfg)
                ev_res = teacher_events_prefill_bundle(st_ev)
                self.assertEqual(len(ev_res["lines"]), 1)
                self.assertIn("breakwater", ev_res["lines"][0])

                st_h = _DummyState("What is the summary of the first book?", cfg)
                h_res = teacher_hierarchy_prefill_bundle(st_h)
                self.assertTrue(any("Harbor Notes" in line for line in h_res["lines"]))
                self.assertTrue(h_res["passages"])

                st_rev = _DummyState("How did Captain Orin really die?", cfg)
                rev_res = teacher_hierarchy_prefill_bundle(st_rev)
                self.assertTrue(any("breakwater" in line for line in rev_res["lines"]))


if __name__ == "__main__":
    unittest.main()
