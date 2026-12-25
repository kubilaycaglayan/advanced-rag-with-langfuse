"""Offline unit tests for full-document warm-KV adversarial fact auditing."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from app.entity_cards.validation import source_inventory
from app.indexing.teacher_fullbook_audit import (
    FULLBOOK_AUDIT_USER_PROMPT,
    apply_audit_findings,
    build_document_audit_batches,
    cli,
    parse_audit_response,
    run_document_audit,
)

CORPUS_SPECIFIC = (
    "millennium",
    "salander",
    "blomkvist",
    "vanger",
    "zalachenko",
    "stockholm",
    "hedeby",
    "anita",
    "harriet",
)


def _no_network(*_args, **_kwargs):
    raise AssertionError("offline test attempted network")


class FakeTeacherClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, messages, **_kwargs):
        self.calls.append(messages)
        if not self.replies:
            raise AssertionError("unexpected extra call")
        return {"choices": [{"message": {"content": self.replies.pop(0)}}]}


class TeacherFullbookAuditTests(unittest.TestCase):
    def setUp(self):
        self.socket_patch = patch.object(socket.socket, "connect", side_effect=_no_network)
        self.socket_patch.start()

    def tearDown(self):
        self.socket_patch.stop()

    def test_prompt_is_corpus_agnostic(self):
        folded = FULLBOOK_AUDIT_USER_PROMPT.casefold()
        for word in CORPUS_SPECIFIC:
            self.assertNotIn(word, folded)
        self.assertIn("simile_literalization", folded)
        self.assertIn("borrowed_identity", folded)
        self.assertIn("self_loop_or_misnaming", folded)

    def test_batching_audit_quote_verification_resume_and_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus_dir = root / "corpus"
            corpus_dir.mkdir()
            doc_text = (
                "Sora Lin was born in 1948, two years older than her cousin Kael Lin. "
                "Sora and her sister Nori looked so alike they could have been twins. "
                "Harbor City closed the east pier during the winter storm after two weeks of heavy gales. "
                "Kael Lin escaped by ferry using the passport Sora Lin lent to her."
            )
            (corpus_dir / "01_harbor_notes.txt").write_text(doc_text, encoding="utf-8")
            sources = source_inventory([
                {
                    "id": "p-1",
                    "book": "01_harbor_notes",
                    "section": "ch1",
                    "paragraph": 1,
                    "part": 1,
                    "text": doc_text,
                }
            ])

            hierarchy = {
                "documents": [{
                    "id": "doc-1",
                    "title": "01_harbor_notes",
                    "summary": "Kael Lin fled with the help of her identical twin, Sora Lin.",
                    "quote": "Kael Lin escaped by ferry using the passport Sora Lin lent to her.",
                    "members": ["p-1"],
                    "chapters": [{
                        "id": "ch-1",
                        "title": "Chapter 1",
                        "summary": "Harbor City closed the pier after two years of heavy gales.",
                        "quote": "Harbor City closed the east pier during the winter storm after two weeks of heavy gales.",
                        "members": ["p-1"],
                        "scenes": [{
                            "id": "sc-1",
                            "title": "Storm",
                            "summary": "Harbor City closed the east pier after two weeks of heavy gales.",
                            "quote": "Harbor City closed the east pier during the winter storm after two weeks of heavy gales.",
                            "members": ["p-1"],
                        }],
                    }],
                }]
            }
            timeline = [
                {
                    "fact": "Kael Lin escaped by ferry after two years of heavy gales.",
                    "document": "01_harbor_notes",
                    "order": 1,
                    "members": ["p-1"],
                }
            ]
            cards = {
                "cards": [{
                    "payload": {
                        "canonical_name": "Kael Lin",
                        "entity_class": "person",
                        "claims": [
                            {"fact": "Kael Lin is Sora Lin's identical twin.", "document": "01_harbor_notes"},
                        ],
                        "relationships": [
                            {"target": "Kael Lin", "relation": "helper who lent passport", "qualification": "escape", "document": "01_harbor_notes"},
                        ],
                    }
                }]
            }

            batches = build_document_audit_batches(
                document_title="01_harbor_notes",
                hierarchy=hierarchy,
                timeline=timeline,
                cards_payload=cards,
            )
            self.assertEqual([b["batch_kind"] for b in batches], [
                "macro_summaries",
                "chapters_and_scenes",
                "timeline_events",
                "entity_cards",
            ])
            # Self-loop must carry deterministic_flag
            rel_item = next(it for it in batches[3]["items"] if it["kind"] == "entity_relationship")
            self.assertIn("SELF_LOOP", rel_item.get("deterministic_flag", ""))

            replies = [
                json.dumps({"findings": [{
                    "node_id": "document:doc-1",
                    "error_class": "simile_literalization",
                    "wrong_excerpt": "her identical twin, Sora Lin",
                    "explanation": "Sora Lin is Kael's cousin born two years earlier, not her twin.",
                    "disproving_quote": "Sora Lin was born in 1948, two years older than her cousin Kael Lin.",
                    "action": "rewrite",
                    "corrected_text": "Kael Lin fled with the help of her cousin, Sora Lin.",
                    "corrected_target": "",
                    "corrected_relation": "",
                    "corrected_qualification": "",
                }]}),
                json.dumps({"findings": [{
                    "node_id": "chapter:ch-1",
                    "error_class": "numeric_or_date",
                    "wrong_excerpt": "two years",
                    "explanation": "Text states two weeks, not two years.",
                    "disproving_quote": "Harbor City closed the east pier during the winter storm after two weeks of heavy gales.",
                    "action": "rewrite",
                    "corrected_text": "Harbor City closed the pier after two weeks of heavy gales.",
                    "corrected_target": "",
                    "corrected_relation": "",
                    "corrected_qualification": "",
                }]}),
                json.dumps({"findings": [{
                    "node_id": "timeline:0:1",
                    "error_class": "numeric_or_date",
                    "wrong_excerpt": "two years",
                    "explanation": "Unverified quote test: fabricate non-existent quote to verify rejection.",
                    "disproving_quote": "This quote does not exist anywhere in the document at all.",
                    "action": "rewrite",
                    "corrected_text": "Should not be applied without verified quote.",
                    "corrected_target": "",
                    "corrected_relation": "",
                    "corrected_qualification": "",
                }]}),
                json.dumps({"findings": [
                    {
                        "node_id": "entity:Kael Lin:claim:0",
                        "error_class": "kinship_or_role",
                        "wrong_excerpt": "identical twin",
                        "explanation": "Cousin, not twin.",
                        "disproving_quote": "Sora Lin was born in 1948, two years older than her cousin Kael Lin.",
                        "action": "drop",
                        "corrected_text": "",
                        "corrected_target": "",
                        "corrected_relation": "",
                        "corrected_qualification": "",
                    },
                    {
                        "node_id": "entity:Kael Lin:relationship:0",
                        "error_class": "self_loop_or_misnaming",
                        "wrong_excerpt": "target=Kael Lin",
                        "explanation": "Self-loop; Sora Lin lent Kael the passport.",
                        "disproving_quote": "Kael Lin escaped by ferry using the passport Sora Lin lent to her.",
                        "action": "rewrite",
                        "corrected_text": "",
                        "corrected_target": "Sora Lin",
                        "corrected_relation": "cousin who lent passport",
                        "corrected_qualification": "escape",
                    },
                ]}),
            ]
            ledger = root / "fullbook-audit.jsonl"
            client = FakeTeacherClient(replies)
            report = run_document_audit(
                corpus_dir=corpus_dir,
                document_title="01_harbor_notes",
                batches=batches,
                client=client,
                ledger_path=ledger,
                sources=sources,
            )
            self.assertEqual(report["total_findings"], 5)
            self.assertEqual(report["verified_findings"], 4)

            # Resume reuses all 4 batches without LLM calls
            resumed = FakeTeacherClient([])
            report2 = run_document_audit(
                corpus_dir=corpus_dir,
                document_title="01_harbor_notes",
                batches=batches,
                client=resumed,
                ledger_path=ledger,
                sources=sources,
            )
            self.assertEqual(resumed.calls, [])
            self.assertEqual(report2["verified_findings"], 4)

            applied = apply_audit_findings(
                findings=report["findings"],
                hierarchy=hierarchy,
                timeline=timeline,
                cards_payload=cards,
                require_quote_verified=True,
            )
            self.assertEqual(applied["applied_count"], 4)
            self.assertEqual(applied["skipped_count"], 1)
            self.assertIn("cousin, Sora Lin", applied["hierarchy"]["documents"][0]["summary"])
            self.assertIn("two weeks", applied["hierarchy"]["documents"][0]["chapters"][0]["summary"])
            self.assertEqual(len(applied["cards"]["cards"][0]["payload"]["claims"]), 0)
            self.assertEqual(applied["cards"]["cards"][0]["payload"]["relationships"][0]["target"], "Sora Lin")

    def test_cli_requires_confirm(self):
        with self.assertRaises(SystemExit):
            cli(["--corpus-dir", "/tmp", "--passages", "/tmp/p.json", "--ledger-dir", "/tmp", "--output-dir", "/tmp"])

    def test_cli_wires_per_document_think_and_sampling(self):
        captured = {}

        class CapturingClient:
            def __init__(self, base_url, **kwargs):
                captured["base_url"] = base_url
                captured.update(kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus_dir = root / "corpus"
            corpus_dir.mkdir()
            (corpus_dir / "01_harbor_notes.txt").write_text(
                "Sora Lin was born in 1948, two years older than her cousin Kael Lin.",
                encoding="utf-8",
            )
            passages = root / "passages.json"
            passages.write_text(json.dumps({"passages": []}), encoding="utf-8")
            hierarchy = root / "hierarchy.json"
            hierarchy.write_text(json.dumps({
                "documents": [{
                    "id": "01_harbor_notes",
                    "title": "01_harbor_notes",
                    "summary": "Sora Lin was born in 1948.",
                    "quote": "Sora Lin was born in 1948",
                    "chapters": [],
                }]
            }), encoding="utf-8")
            with patch("app.indexing.teacher_fullbook_audit.LlamaServerClient", CapturingClient), patch(
                "app.indexing.teacher_fullbook_audit.run_document_audit",
                return_value={"findings": [], "total_items_audited": 1, "total_findings": 0, "verified_findings": 0},
            ):
                rc = cli([
                    "--corpus-dir", str(corpus_dir),
                    "--document", "01_harbor_notes",
                    "--passages", str(passages),
                    "--hierarchy", str(hierarchy),
                    "--ledger-dir", str(root / "ledger"),
                    "--output-dir", str(root / "out"),
                    "--think", "low",
                    "--temperature", "0.2",
                    "--confirm-inference",
                ])
            self.assertEqual(rc, 0)
            self.assertEqual(captured.get("think"), "low")
            self.assertEqual(captured.get("temperature"), 0.2)
            self.assertIs(captured.get("frozen_prefix"), False)

    def test_relationship_partial_rewrite_and_corrected_text_fallback(self):
        cards = {
            "cards": [{
                "payload": {
                    "canonical_name": "Harbor Guild",
                    "entity_class": "organization",
                    "claims": [],
                    "relationships": [
                        {
                            "target": "Sora Lin",
                            "relation": "director",
                            "qualification": "served three months before retiring in 1990",
                        },
                        {
                            "target": "Kael Lin",
                            "relation": "rival bidder",
                            "qualification": "worked with the guild in winter",
                        },
                        {
                            "target": "Harbor Guild",
                            "relation": "parent office",
                            "qualification": "self-loop entry",
                        },
                    ],
                }
            }]
        }
        raw = json.dumps({
            "findings": [
                {
                    "node_id": "entity:Harbor Guild:relationship:0",
                    "error_class": "numeric_or_date",
                    "wrong_excerpt": "served three months",
                    "explanation": "Served thirty years, not three months.",
                    "disproving_quote": "Sora Lin served thirty years before retiring in 1990.",
                    "action": "rewrite",
                    "corrected_text": "served thirty years before retiring in 1990",
                    "corrected_target": "",
                    "corrected_relation": "",
                    "corrected_qualification": "",
                },
                {
                    "node_id": "entity:Harbor Guild:relationship:1",
                    "error_class": "kinship_or_role",
                    "wrong_excerpt": "rival bidder",
                    "explanation": "Kael was an advisor, not a rival.",
                    "disproving_quote": "Kael Lin advised the guild in winter.",
                    "action": "rewrite",
                    "corrected_text": "",
                    "corrected_target": "",
                    "corrected_relation": "winter advisor",
                    "corrected_qualification": "",
                },
                {
                    "node_id": "entity:Harbor Guild:relationship:2",
                    "error_class": "factual_contradiction",
                    "wrong_excerpt": "self-loop entry",
                    "explanation": "Self-loop should be dropped.",
                    "disproving_quote": "",
                    "action": "drop",
                    "corrected_text": "",
                    "corrected_target": "",
                    "corrected_relation": "",
                    "corrected_qualification": "",
                },
            ]
        })
        valid_ids = {
            "entity:Harbor Guild:relationship:0",
            "entity:Harbor Guild:relationship:1",
            "entity:Harbor Guild:relationship:2",
        }
        parsed = parse_audit_response(raw, valid_node_ids=valid_ids)
        self.assertEqual(len(parsed), 3)
        parsed[0]["quote_verified"] = True
        parsed[1]["quote_verified"] = True
        parsed[2]["quote_verified"] = False  # existing self-loop should still apply
        for item in parsed:
            item["script_clean"] = True
        applied = apply_audit_findings(
            findings=parsed,
            cards_payload=cards,
            require_quote_verified=True,
        )
        self.assertEqual(applied["applied_count"], 3)
        rels = applied["cards"]["cards"][0]["payload"]["relationships"]
        self.assertEqual(len(rels), 2)
        # Relationship 0: relation & target preserved, qualification updated via corrected_text fallback
        self.assertEqual(rels[0]["target"], "Sora Lin")
        self.assertEqual(rels[0]["relation"], "director")
        self.assertEqual(rels[0]["qualification"], "served thirty years before retiring in 1990")
        # Relationship 1: relation updated, existing qualification preserved (not wiped!)
        self.assertEqual(rels[1]["relation"], "winter advisor")
        self.assertEqual(rels[1]["qualification"], "worked with the guild in winter")

    def test_macro_drop_coerces_to_flag_only_without_crashing_batch(self):
        raw = json.dumps({
            "findings": [{
                "node_id": "scene:01_harbor-ch-1-sc-1",
                "error_class": "numeric_or_date",
                "wrong_excerpt": "Belongs to next chapter",
                "explanation": "Scene belongs to chapter 2, not chapter 1.",
                "disproving_quote": "Chapter 2 opens at dawn.",
                "action": "drop",
                "corrected_text": "",
                "corrected_target": "",
                "corrected_relation": "",
                "corrected_qualification": "",
            }]
        })
        parsed = parse_audit_response(raw, valid_node_ids={"scene:01_harbor-ch-1-sc-1"})
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["action"], "flag_only")
        parsed[0]["quote_verified"] = True
        parsed[0]["script_clean"] = True
        applied = apply_audit_findings(
            findings=parsed,
            hierarchy={"documents": [{"id": "01_harbor", "title": "01_harbor", "chapters": [{"id": "01_harbor-ch-1", "scenes": [{"id": "01_harbor-ch-1-sc-1", "summary": "Original"}]}]}]},
            require_quote_verified=True,
        )
        self.assertEqual(applied["applied_count"], 0)
        self.assertEqual(applied["skipped"][0]["reason"], "flag_only_requires_manual_review")


if __name__ == "__main__":
    unittest.main()
