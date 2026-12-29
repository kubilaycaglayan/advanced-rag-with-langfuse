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
    def test_v234_release_unchanged_and_opt_in_scene_override_works(self):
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

    def test_who_query_prefers_person_and_cross_card_fallback_works_without_anchors(self):
        data = _fake_v2_data()
        # Add an event sharing a surname with a person, plus an organization with descriptive claims.
        data["entities"]["ent_lin_event"] = {"id": "ent_lin_event", "label": "Disappearance of Lin", "class": "event", "mention_evidence": ["ev1"] * 20}
        data["entities"]["ent_guild"] = {"id": "ent_guild", "label": "The Lantern Guild", "class": "organization", "mention_evidence": ["ev1"]}
        data["claims"]["c5"] = {
            "id": "c5", "kind": "property", "subject": "ent_guild", "object": None,
            "predicate": "has_property", "property": "role",
            "value": "Secret harbor faction protecting smugglers and forging passports.",
            "unit": None, "time": None, "negated": False,
            "support_assessment": {"status": "supported", "reason": ""},
            "support": ["ev3"], "context_passage_ids": [], "extraction_context": [],
        }
        data["cards"].append({"key": "ent_lin_event", "name": "Disappearance of Lin", "types": ["event"], "mentions": 20, "members": ["11111111-0000-0000-0000-000000000001"], "claim_ids": ["c1"], "aliases": []})
        data["cards"].append({"key": "ent_guild", "name": "The Lantern Guild", "types": ["organization"], "mentions": 3, "members": ["33333333-0000-0000-0000-000000000003"], "claim_ids": ["c5"], "aliases": []})
        data["cards_by_id"]["ent_lin_event"] = data["cards"][-2]
        data["cards_by_id"]["ent_guild"] = data["cards"][-1]
        data["mentions"]["ent_lin_event"] = 20
        data["mentions"]["ent_guild"] = 3
        data["names_index"]["disappearance of lin"] = ["ent_lin_event"]
        data["names_index"]["the lantern guild"] = ["ent_guild"]

        anchors = resolve_teacher_entities("Who was Lin?", data)
        self.assertEqual(anchors[0], "ent_sora")

        cfg = ResolvedPipelineConfig()
        fake_passages = [{"id": "33333333-0000-0000-0000-000000000003", "book": "Harbor Notes", "chapter": "Ch 3", "text": "The Lantern Guild protected smugglers."}]
        with patch("app.retrieval.teacher_indexes.selected_cards", return_value=data), patch(
            "app.retrieval.teacher_indexes.passage_access",
            side_effect=lambda _col, fn, **_kw: fn(fake_passages),
        ), patch("app.retrieval.teacher_indexes.remember_support"):
            st = _DummyState("What is the secret harbor faction protecting smugglers and forging passports?", cfg)
            bundle = teacher_entity_prefill_bundle(st)
            self.assertTrue(any("The Lantern Guild" in line for line in bundle["lines"]))

    def test_teacher_draft_catalog_versions_load_and_auto_resolve(self):
        from app.pipelines.catalog import load_catalog

        catalog = load_catalog()
        self.assertEqual(catalog.default, "v2.65")
        for vid in ("v2.35", "v2.36", "v2.37", "v2.38", "v2.39", "v2.40", "v2.41", "v2.42", "v2.43", "v2.44", "v2.45"):
            self.assertIn(vid, catalog.versions)
            self.assertEqual(catalog.versions[vid]["status"], "draft")
            resolved = resolve(vid, catalog=catalog)
            self.assertEqual(resolved.version, vid)
            self.assertEqual(resolved.status, "draft")

        r35 = resolve("v2.35", catalog=catalog)
        self.assertFalse(r35.agent_settings.disable_unused_indexes)
        self.assertTrue(r35.agent_settings.teacher_entity_prefill)
        self.assertTrue(bool(r35.config.entity_index))
        self.assertIsNone(r35.config.scene_collection_override)

        r39 = resolve("v2.39", catalog=catalog)
        self.assertFalse(r39.agent_settings.disable_unused_indexes)
        self.assertTrue(bool(r39.config.entity_index))
        self.assertTrue(bool(r39.config.scene_collection_override))
        self.assertTrue(bool(r39.config.teacher_events_path))
        self.assertTrue(bool(r39.config.teacher_hierarchy_path))

        r40 = resolve("v2.40", catalog=catalog)
        self.assertTrue(r40.agent_settings.disable_unused_indexes)
        self.assertTrue(bool(r40.config.entity_index))

        r41 = resolve("v2.41", catalog=catalog)
        self.assertEqual(r41.agent_settings.model, "qwen3:8b")
        self.assertFalse(r41.agent_settings.disable_unused_indexes)

        r42 = resolve("v2.42", catalog=catalog)
        self.assertEqual(r42.agent_settings.model, "qwen3:4b-instruct-2507-q4_K_M")

    def test_compact_tool_formatter_for_v2_entity_tools(self):
        from app.agent.latency import format_tool_message

        class _MockSettings:
            compact_tool_outputs = True
            preserve_kv_cache_compaction = True

        class _MockState:
            settings = _MockSettings()
            shown_snippet_ids = set()
            shown_full_ids = set()
            shown_scene_ids = set()
            trace = []

        txt = format_tool_message(_MockState(), "entity_card", {
            "artifact_id": "ec2_test",
            "name": "Sora Lin",
            "types": ["person"],
            "aliases": ["Ferry Ghost"],
            "claims": [{"text": "Fled south", "support_passage_ids": ["11111111-0000-0000-0000-000000000001"]}],
        })
        self.assertIn("entity: Sora Lin", txt)
        self.assertIn("[11111111]", txt)
        self.assertNotIn("artifact_id", txt)

    def test_summary_typo_cue_and_wave4_drafts_and_compact_grounding(self):
        from app.agent.latency import should_skip_coverage_rewrite
        from app.pipelines.catalog import load_catalog

        fake_passages = [
            {"id": "11111111-0000-0000-0000-000000000001", "book": "Harbor Notes", "chapter": "Ch 1", "text": "Sora Lin fled south."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            h_path = Path(tmp) / "hierarchy.json"
            h_path.write_text(json.dumps({
                "documents": [{
                    "id": "doc1", "title": "Harbor Notes",
                    "summary": "Sora Lin uncovers the harbor ledger.",
                    "members": ["11111111-0000-0000-0000-000000000001"],
                    "chapters": [],
                }],
            }), encoding="utf-8")
            cfg = ResolvedPipelineConfig(teacher_hierarchy_path=str(h_path))
            with patch(
                "app.retrieval.teacher_indexes.passage_access",
                side_effect=lambda _col, fn, **_kw: fn(fake_passages),
            ):
                st_typo = _DummyState("give me a sumary of the first book", cfg)
                res = teacher_hierarchy_prefill_bundle(st_typo)
                self.assertTrue(any("Harbor Notes" in line for line in res["lines"]))

        catalog = load_catalog()
        self.assertEqual(catalog.default, "v2.65")
        self.assertFalse(resolve("v2.34", catalog=catalog).agent_settings.teacher_compact_grounding)
        for vid, expected_scenes in (("v2.46", False), ("v2.47", False), ("v2.48", False), ("v2.49", True)):
            r = resolve(vid, catalog=catalog)
            self.assertEqual(r.status, "draft")
            self.assertFalse(r.agent_settings.initial_scene_probe)
            self.assertTrue(r.agent_settings.disable_unused_indexes)
            self.assertTrue(r.agent_settings.teacher_compact_grounding)
            self.assertEqual(r.agent_settings.max_turns, 3)
            self.assertEqual(bool(r.config.scene_collection_override), expected_scenes)
            self.assertTrue(bool(r.config.entity_index))
            self.assertTrue(bool(r.config.teacher_events_path))
            self.assertTrue(bool(r.config.teacher_hierarchy_path))

        for vid in ("v2.50", "v2.51", "v2.52"):
            r = resolve(vid, catalog=catalog)
            self.assertEqual(r.status, "released" if vid == "v2.51" else "draft")
            self.assertTrue(r.agent_settings.initial_scene_probe)
            self.assertTrue(r.agent_settings.disable_unused_indexes)
            self.assertFalse(r.agent_settings.teacher_compact_grounding)
            self.assertEqual(r.agent_settings.max_turns, 3)
            self.assertIsNone(r.config.scene_collection_override)
            self.assertTrue(bool(r.config.entity_index))
            self.assertTrue(bool(r.config.teacher_events_path))
            self.assertTrue(bool(r.config.teacher_hierarchy_path))

        class _S:
            teacher_compact_grounding = True
            skip_wasted_coverage_rewrite = True
            skip_redundant_synthesis = True

        class _St:
            settings = _S()

        ans = "Sora Lin arrived at the harbor pier, confronted the ledger keeper, and fled south on the ferry [11111111] with Kael's passport."
        self.assertTrue(should_skip_coverage_rewrite(_St(), ans, ["11111111"], {"arrival"}))


    def test_wave5_prompt_tweak_settings_defaults_and_prompt_injection(self):
        """Verify Wave 5 settings: defaults False, v2.34-v2.52 unchanged, prompt injection when enabled, zero corpus terms."""
        from app.agent.latency import system_prompt_for
        from app.pipelines.catalog import load_catalog
        from app.settings_definitions import AgentSettings

        catalog = load_catalog()
        self.assertEqual(catalog.default, "v2.65")

        # 1. Defaults are False on AgentSettings
        defaults = AgentSettings()
        self.assertFalse(defaults.prefill_gap_tool_escalation)
        self.assertFalse(defaults.strict_out_of_corpus_abstention)
        self.assertFalse(defaults.passage_strict_inline_citations)

        # 2. v2.34-v2.52 all have the 3 new settings as False (unchanged)
        for vid in ("v2.34", "v2.35", "v2.36", "v2.37", "v2.38", "v2.39", "v2.40",
                     "v2.41", "v2.42", "v2.43", "v2.44", "v2.45", "v2.46", "v2.47",
                     "v2.48", "v2.49", "v2.50", "v2.51", "v2.52"):
            r = resolve(vid, catalog=catalog)
            self.assertFalse(r.agent_settings.prefill_gap_tool_escalation, f"{vid} should have prefill_gap_tool_escalation=False")
            self.assertFalse(r.agent_settings.strict_out_of_corpus_abstention, f"{vid} should have strict_out_of_corpus_abstention=False")
            self.assertFalse(r.agent_settings.passage_strict_inline_citations, f"{vid} should have passage_strict_inline_citations=False")

        # 3. v2.53 and v2.54 have all 3 settings as True
        for vid in ("v2.53", "v2.54"):
            r = resolve(vid, catalog=catalog)
            self.assertEqual(r.status, "draft")
            self.assertTrue(r.agent_settings.prefill_gap_tool_escalation, f"{vid} should have prefill_gap_tool_escalation=True")
            self.assertTrue(r.agent_settings.strict_out_of_corpus_abstention, f"{vid} should have strict_out_of_corpus_abstention=True")
            self.assertTrue(r.agent_settings.passage_strict_inline_citations, f"{vid} should have passage_strict_inline_citations=True")

        # 4. Prompt injection when enabled — verify rules are appended
        class _S:
            compact_tool_schemas = False
            first_pass_citations = False
            prefill_turn1_fastpath = False
            native_plain_text_answers = False
            prefill_gap_tool_escalation = True
            strict_out_of_corpus_abstention = True
            passage_strict_inline_citations = True

        prompt = system_prompt_for(_S(), None)
        self.assertIn("PREFILL GAP ESCALATION RULE", prompt)
        self.assertIn("STRICT OUT-OF-CORPUS ABSTENTION RULE", prompt)
        self.assertIn("PASSAGE-STRICT INLINE CITATION RULE", prompt)

        # 5. Zero corpus terms in the INJECTED rules (not the base SYSTEM_PROMPT which is corpus-specific)
        # Extract only the appended Wave 5 rules by finding the rule markers
        rules_start = prompt.find("PREFILL GAP ESCALATION RULE")
        self.assertGreaterEqual(rules_start, 0, "Wave 5 rules should be injected")
        injected_rules = prompt[rules_start:]
        rules_lower = injected_rules.lower()
        corpus_terms = ["millennium", "salander", "harriet", "vanger", "zalachenko",
                        "gottfried", "blomkvist", "niedermann", "gullberg", "palmgren",
                        "larsson", "dragon tattoo", "hornet", "[e1]", "[e2]"]
        for term in corpus_terms:
            self.assertNotIn(term, rules_lower, f"Injected rules contain corpus term: {term}")

        # 6. Prompt rules are NOT injected when settings are disabled
        class _S_off:
            compact_tool_schemas = False
            first_pass_citations = False
            prefill_turn1_fastpath = False
            native_plain_text_answers = False
            prefill_gap_tool_escalation = False
            strict_out_of_corpus_abstention = False
            passage_strict_inline_citations = False

        prompt_off = system_prompt_for(_S_off(), None)
        self.assertNotIn("PREFILL GAP ESCALATION RULE", prompt_off)
        self.assertNotIn("STRICT OUT-OF-CORPUS ABSTENTION RULE", prompt_off)
        self.assertNotIn("PASSAGE-STRICT INLINE CITATION RULE", prompt_off)

    def test_concise_grounded_answers_setting_prompt_and_drafts(self):
        """The concise rule is opt-in, corpus-agnostic, and limited to the two new drafts."""
        from app.agent.latency import system_prompt_for
        from app.pipelines.catalog import load_catalog
        from app.settings_definitions import AgentSettings

        catalog = load_catalog()
        self.assertFalse(AgentSettings().concise_grounded_answers)

        # Every pre-existing pipeline remains unchanged and uses the default False value.
        for number in range(34, 56):
            version = f"v2.{number}"
            self.assertNotIn("concise_grounded_answers", catalog.get(version)["agent"])
            self.assertFalse(resolve(version, catalog=catalog).agent_settings.concise_grounded_answers)

        expected = (
            "CONCISE GROUNDED ANSWER RULE:\n"
            "- Answer directly in 2-4 crisp sentences (or compact bullets for multi-item lists).\n"
            "- Omit preamble, background not requested by the question, and repetitive recaps, while keeping every required fact and exact inline [xxxxxxxx] passage citation."
        )
        enabled_prompt = system_prompt_for(AgentSettings(concise_grounded_answers=True), None)
        self.assertIn(expected, enabled_prompt)
        disabled_prompt = system_prompt_for(AgentSettings(), None)
        self.assertNotIn("CONCISE GROUNDED ANSWER RULE", disabled_prompt)

        injected = enabled_prompt.split("CONCISE GROUNDED ANSWER RULE:", 1)[1].lower()
        corpus_terms = ["millennium", "salander", "harriet", "vanger", "zalachenko",
                        "gottfried", "blomkvist", "niedermann", "gullberg", "palmgren",
                        "larsson", "dragon tattoo", "hornet", "[e1]", "[e2]"]
        for term in corpus_terms:
            self.assertNotIn(term, injected, f"Injected concise rule contains corpus term: {term}")

        concise = resolve("v2.56", catalog=catalog)
        fast = resolve("v2.57", catalog=catalog)
        self.assertEqual(concise.status, "draft")
        self.assertEqual(fast.status, "draft")
        self.assertEqual(concise.agent_settings.max_turns, 3)
        self.assertEqual(fast.agent_settings.max_turns, 2)
        for resolved in (concise, fast):
            self.assertEqual(resolved.agent_settings.num_predict, 450)
            self.assertFalse(resolved.agent_settings.prefill_gap_tool_escalation)
            self.assertTrue(resolved.agent_settings.strict_out_of_corpus_abstention)
            self.assertTrue(resolved.agent_settings.passage_strict_inline_citations)
            self.assertTrue(resolved.agent_settings.concise_grounded_answers)
        expected_fast = dict(concise.agent_settings.__dict__)
        expected_fast["max_turns"] = 2
        self.assertEqual(fast.agent_settings.__dict__, expected_fast)

    def test_eval_harness_provider_and_reasoning_overrides(self):
        """The experiment CLI forwards only explicit provider and effort overrides."""
        import importlib.util
        from types import SimpleNamespace

        path = Path(__file__).resolve().parents[1] / (
            "docs/experiments/2026-12-24-teacher-generated/phase5-6-eval/run_ab_eval.py"
        )
        spec = importlib.util.spec_from_file_location("phase5_run_ab_eval", path)
        harness = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(harness)

        def make_args(**overrides):
            values = {
                "model": None,
                "use_entity_cards": False,
                "entity_index": "entity-index",
                "use_scenes": False,
                "scene_collection": "scene-collection",
                "use_events": False,
                "events_path": "events-path",
                "use_hierarchy": False,
                "hierarchy_path": "hierarchy-path",
                "provider": None,
                "reasoning_effort": None,
            }
            values.update(overrides)
            return SimpleNamespace(**values)

        self.assertEqual(harness.build_settings(make_args()), {})
        self.assertEqual(
            harness.build_settings(make_args(provider="openai", reasoning_effort="none")),
            {"agent_provider": "openai", "agent_reasoning_effort": "none"},
        )
        for effort in ("none", "low", "medium", "high", "xhigh", "max"):
            settings = harness.build_settings(make_args(provider="openai", reasoning_effort=effort))
            self.assertEqual(settings["agent_reasoning_effort"], effort)
        self.assertEqual(
            harness.build_settings(make_args(provider="ollama", model="qwen3:8b")),
            {"agent_model": "qwen3:8b", "agent_provider": "ollama"},
        )
        with self.assertRaises(ValueError):
            harness.build_settings(make_args(model="not-allowed"))

        settings = harness.build_settings(make_args(provider="openai", reasoning_effort="none"))
        resolved = resolve("v2.51", settings)
        self.assertEqual(resolved.agent_settings.provider, "openai")
        self.assertEqual(resolved.agent_settings.model, "gpt-6-luna")
        self.assertEqual(resolved.agent_settings.reasoning_effort, "none")

    def test_v259_hierarchy_broad_prefill_fallback_and_isolation(self):
        from types import SimpleNamespace

        base = resolve("v2.51")
        draft = resolve("v2.59")
        self.assertEqual(base.status, "released")
        self.assertFalse(base.agent_settings.teacher_hierarchy_broad_prefill)
        self.assertEqual(draft.status, "released")
        self.assertTrue(draft.agent_settings.teacher_hierarchy_broad_prefill)

        fake_hierarchy = {
            "corpus_main_plotline": {
                "title": "Harbor Investigation",
                "summary": "An archivist and a navigator uncover smuggling across three coastal volumes.",
                "members": ["11111111-0000-0000-0000-000000000001"],
            },
            "documents": [
                {
                    "title": "Volume One",
                    "summary": "In Volume One the archivist arrives at the lighthouse and finds forged ledgers.",
                    "members": ["22222222-0000-0000-0000-000000000002"],
                    "chapters": [{"title": "Ch 1", "summary": "Arrival.", "members": ["22222222-0000-0000-0000-000000000002"]}],
                },
                {
                    "title": "Volume Two",
                    "summary": "In Volume Two the navigator traces the fleet across the northern strait.",
                    "members": ["33333333-0000-0000-0000-000000000003"],
                    "chapters": [],
                },
            ],
        }
        fake_passages = [
            {"id": "11111111-0000-0000-0000-000000000001", "book": "Volume One", "chapter": "Ch 1", "text": "Smuggling ledgers."},
            {"id": "22222222-0000-0000-0000-000000000002", "book": "Volume One", "chapter": "Ch 1", "text": "Forged ledgers at the lighthouse."},
            {"id": "33333333-0000-0000-0000-000000000003", "book": "Volume Two", "chapter": "Ch 1", "text": "Fleet in the northern strait."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            hpath = Path(tmp) / "hierarchy.json"
            hpath.write_text(json.dumps(fake_hierarchy), encoding="utf-8")
            cfg = ResolvedPipelineConfig(teacher_hierarchy_path=str(hpath))

            # Without flag (v2.51): stopword-only ambiguous question returns empty.
            st_off = _DummyState("What is this about?", cfg)
            st_off.settings = SimpleNamespace(teacher_hierarchy_broad_prefill=False)
            with patch("app.retrieval.teacher_indexes._load_passages_by_ids", return_value=fake_passages):
                out_off = teacher_hierarchy_prefill_bundle(st_off)
            self.assertEqual(out_off["lines"], [])

            # With flag (v2.59): returns corpus main plotline + document summaries and grounded passages.
            st_on = _DummyState("What is this about?", cfg)
            st_on.settings = SimpleNamespace(teacher_hierarchy_broad_prefill=True)
            with patch("app.retrieval.teacher_indexes._load_passages_by_ids", return_value=fake_passages):
                out_on = teacher_hierarchy_prefill_bundle(st_on)
            self.assertGreaterEqual(len(out_on["lines"]), 3)
            joined = "\n".join(out_on["lines"])
            self.assertIn("Harbor Investigation", joined)
            self.assertIn("Volume One", joined)
            self.assertIn("Volume Two", joined)
            self.assertEqual(len(out_on["passages"]), 3)

            # Specific multi-word event question mentioning "plot" with no hierarchy hit must NOT trigger corpus-wide fallback.
            st_spec = _DummyState("How did the watchmaker repair the brass timepiece and sum up the plot of this specific event?", cfg)
            st_spec.settings = SimpleNamespace(teacher_hierarchy_broad_prefill=True)
            with patch("app.retrieval.teacher_indexes._load_passages_by_ids", return_value=fake_passages), \
                 patch("app.retrieval.teacher_indexes._semantic_scores_for_texts", return_value=[]):
                out_spec = teacher_hierarchy_prefill_bundle(st_spec, weak_retrieval=False)
            self.assertEqual(out_spec["lines"], [])

    def test_v260_get_summary_tool_and_prompt_isolation(self):
        from types import SimpleNamespace
        from app.agent.latency import system_prompt_for, tool_specs_for
        from app.agent.schemas import _tool_specs
        from app.retrieval.teacher_indexes import tool_get_summary

        base = resolve("v2.51")
        draft = resolve("v2.60")
        self.assertFalse(base.agent_settings.teacher_hierarchy_tool)
        self.assertTrue(draft.agent_settings.teacher_hierarchy_tool)
        self.assertFalse(draft.agent_settings.teacher_hierarchy_broad_prefill)

        base_names = [s["function"]["name"] for s in tool_specs_for(SimpleNamespace(settings=base.agent_settings), _tool_specs)]
        draft_names = [s["function"]["name"] for s in tool_specs_for(SimpleNamespace(settings=draft.agent_settings), _tool_specs)]
        self.assertNotIn("get_summary", base_names)
        self.assertIn("get_summary", draft_names)
        self.assertNotIn("get_summary", system_prompt_for(base.agent_settings, None))
        self.assertIn("get_summary", system_prompt_for(draft.agent_settings, None))

        fake_hierarchy = {
            "corpus_main_plotline": {"title": "Main Arc", "summary": "Archivist uncovers smuggling.", "members": ["11111111-0000-0000-0000-000000000001"]},
            "documents": [{"title": "Volume One", "summary": "Lighthouse ledgers discovered.", "members": ["22222222-0000-0000-0000-000000000002"], "chapters": []}],
        }
        fake_passages = [
            {"id": "11111111-0000-0000-0000-000000000001", "book": "Volume One", "chapter": "Ch 1", "text": "Smuggling."},
            {"id": "22222222-0000-0000-0000-000000000002", "book": "Volume One", "chapter": "Ch 1", "text": "Lighthouse ledgers."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            hpath = Path(tmp) / "hierarchy.json"
            hpath.write_text(json.dumps(fake_hierarchy), encoding="utf-8")
            cfg = ResolvedPipelineConfig(teacher_hierarchy_path=str(hpath))
            st = _DummyState("What is this about?", cfg)
            with patch("app.retrieval.teacher_indexes._load_passages_by_ids", return_value=fake_passages):
                out = tool_get_summary(st, {"scope": "corpus"})
            self.assertEqual(len(out["summaries"]), 2)
            self.assertEqual(len(out["passages"]), 2)

    def test_v261_events_broad_prefill_semantic_and_chronology_fallback(self):
        from types import SimpleNamespace

        base = resolve("v2.51")
        draft = resolve("v2.61")
        self.assertFalse(base.agent_settings.teacher_events_broad_prefill)
        self.assertTrue(draft.agent_settings.teacher_events_broad_prefill)
        self.assertFalse(draft.agent_settings.teacher_hierarchy_broad_prefill)
        self.assertFalse(draft.agent_settings.teacher_hierarchy_tool)

        fake_events = [
            {"fact": "The archivist arrives at the coastal tower.", "people": ["Maren"], "members": ["11111111-0000-0000-0000-000000000001"]},
            {"fact": "A ciphered manifest is discovered beneath the floorboards.", "people": ["Maren", "Tor"], "members": ["22222222-0000-0000-0000-000000000002"]},
            {"fact": "The smuggler fleet is intercepted at dawn.", "people": ["Tor"], "members": ["33333333-0000-0000-0000-000000000003"]},
        ]
        fake_passages = [
            {"id": "11111111-0000-0000-0000-000000000001", "book": "Vol 1", "chapter": "Ch 1", "text": "Arrival."},
            {"id": "22222222-0000-0000-0000-000000000002", "book": "Vol 1", "chapter": "Ch 2", "text": "Manifest."},
            {"id": "33333333-0000-0000-0000-000000000003", "book": "Vol 1", "chapter": "Ch 3", "text": "Intercepted."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            epath = Path(tmp) / "timeline-events.json"
            epath.write_text(json.dumps(fake_events), encoding="utf-8")
            cfg = ResolvedPipelineConfig(teacher_events_path=str(epath))

            # Broad timeline query with no content keywords returns empty on v2.51, milestone slice on v2.61.
            st_off = _DummyState("What happened in order?", cfg)
            st_off.settings = SimpleNamespace(teacher_events_broad_prefill=False)
            with patch("app.retrieval.teacher_indexes._load_passages_by_ids", return_value=fake_passages):
                self.assertEqual(teacher_events_prefill_bundle(st_off)["lines"], [])

            st_on = _DummyState("What happened in order?", cfg)
            st_on.settings = SimpleNamespace(teacher_events_broad_prefill=True)
            with patch("app.retrieval.teacher_indexes._load_passages_by_ids", return_value=fake_passages):
                out_on = teacher_events_prefill_bundle(st_on)
            self.assertEqual(len(out_on["lines"]), 3)

            # Paraphrased semantic hit with zero lexical overlap succeeds when cosine >= floor.
            st_sem = _DummyState("How did they uncover the secret shipping document?", cfg)
            st_sem.settings = SimpleNamespace(teacher_events_broad_prefill=True)
            with patch("app.retrieval.teacher_indexes._load_passages_by_ids", return_value=fake_passages), \
                 patch("app.retrieval.teacher_indexes._semantic_scores_for_texts", return_value=[0.1, 0.72, 0.2]):
                out_sem = teacher_events_prefill_bundle(st_sem)
            self.assertEqual(len(out_sem["lines"]), 1)
            self.assertIn("ciphered manifest", out_sem["lines"][0])

    def test_v262_search_timeline_tool_and_prompt_isolation(self):
        from types import SimpleNamespace
        from app.agent.latency import system_prompt_for, tool_specs_for
        from app.agent.schemas import _tool_specs
        from app.retrieval.teacher_indexes import tool_search_timeline

        base = resolve("v2.51")
        draft = resolve("v2.62")
        self.assertFalse(base.agent_settings.teacher_events_tool)
        self.assertTrue(draft.agent_settings.teacher_events_tool)
        self.assertFalse(draft.agent_settings.teacher_events_broad_prefill)

        base_names = [s["function"]["name"] for s in tool_specs_for(SimpleNamespace(settings=base.agent_settings), _tool_specs)]
        draft_names = [s["function"]["name"] for s in tool_specs_for(SimpleNamespace(settings=draft.agent_settings), _tool_specs)]
        self.assertNotIn("search_timeline", base_names)
        self.assertIn("search_timeline", draft_names)
        self.assertNotIn("search_timeline", system_prompt_for(base.agent_settings, None))
        self.assertIn("search_timeline", system_prompt_for(draft.agent_settings, None))

        fake_events = [
            {"fact": "Maren arrives at the lighthouse.", "people": ["Maren"], "members": ["11111111-0000-0000-0000-000000000001"]},
            {"fact": "Tor reveals the forged ledger to Maren.", "people": ["Tor", "Maren"], "members": ["22222222-0000-0000-0000-000000000002"]},
        ]
        fake_passages = [
            {"id": "11111111-0000-0000-0000-000000000001", "book": "Vol 1", "chapter": "Ch 1", "text": "Arrival."},
            {"id": "22222222-0000-0000-0000-000000000002", "book": "Vol 1", "chapter": "Ch 2", "text": "Ledger."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            epath = Path(tmp) / "timeline-events.json"
            epath.write_text(json.dumps(fake_events), encoding="utf-8")
            cfg = ResolvedPipelineConfig(teacher_events_path=str(epath))
            st = _DummyState("What happened to Tor?", cfg)
            with patch("app.retrieval.teacher_indexes._load_passages_by_ids", return_value=fake_passages):
                out = tool_search_timeline(st, {"people": ["Tor"], "limit": 5})
            self.assertEqual(len(out["events"]), 1)
            self.assertEqual(out["events"][0]["event_num"], 2)


if __name__ == "__main__":
    unittest.main()
