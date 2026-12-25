"""Offline fact-vs-passage entailment tests. No GPU, Ollama, llama-server, or Qdrant."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from app.entity_cards.validation import source_inventory
from app.indexing.teacher_verify import (
    ENTAILMENT_SYSTEM_PROMPT,
    ENTAILMENT_USER_PROMPT,
    LOCAL_SPAN_KINDS,
    NEIGHBOR_RADIUS,
    cli,
    collect_entity_claim_items,
    collect_hierarchy_items,
    collect_timeline_items,
    entailment_user_prompt,
    filter_local_span_items,
    neighbor_passages,
    parse_verdict_payload,
    run_verify,
    summarize_verdicts,
)

FIXTURE = Path("tests/fixtures/teacher_stage4/synthetic.json")
CORPUS_SPECIFIC = (
    "millennium",
    "salander",
    "blomkvist",
    "vanger",
    "zalachenko",
    "stockholm",
    "hedeby",
)


def _no_network(*_args, **_kwargs):
    raise AssertionError("offline test attempted network")


class FakeVerifyClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.thinks = []

    def complete(self, messages, think=False):
        self.calls.append(messages)
        self.thinks.append(bool(think))
        if not self.replies:
            raise AssertionError("unexpected extra verify call")
        return {"message": {"content": self.replies.pop(0)}}


class TeacherVerifyTests(unittest.TestCase):
    def setUp(self):
        self.socket_patch = patch.object(socket.socket, "connect", side_effect=_no_network)
        self.socket_patch.start()
        self.fixture = json.loads(FIXTURE.read_text())
        self.sources = source_inventory(self.fixture["passages"])

    def tearDown(self):
        self.socket_patch.stop()

    def test_prompts_are_corpus_agnostic(self):
        prompt = entailment_user_prompt(
            claim="The clerk stored the key after the inventory count.",
            quote="Mira Chen stored the brass key in the archive drawer after the inventory count.",
            document="Harbor Notes",
            passages="[p-notes-2]\nMira Chen stored the brass key in the archive drawer after the inventory count.",
        )
        folded = (ENTAILMENT_SYSTEM_PROMPT + "\n" + ENTAILMENT_USER_PROMPT + "\n" + prompt).casefold()
        for word in CORPUS_SPECIFIC:
            self.assertNotIn(word, folded)
        self.assertIn("supported|contradicted|unsupported", prompt)
        self.assertIn("neighbor passages", prompt.casefold())

    def test_neighbor_window_stays_inside_the_same_document(self):
        passages = []
        for index in range(1, 9):
            passages.append({
                "id": f"p-notes-{index}",
                "text": f"Harbor clerk {index:02d} stored brass key {index:02d} in archive drawer {index:02d} after count {index:02d}.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": index,
                "paragraph_end": index,
                "part": 1,
                "part_end": 1,
            })
        passages.append({
            "id": "p-ledger-1",
            "text": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
            "book": "Northwind Ledger",
            "book_file": "northwind-ledger.txt",
            "section": "s1",
            "paragraph": 1,
            "paragraph_end": 1,
            "part": 1,
            "part_end": 1,
        })
        sources = source_inventory(passages)
        window = neighbor_passages("p-notes-4", sources)
        ids = [row["id"] for row in window]
        self.assertEqual(
            ids,
            ["p-notes-1", "p-notes-2", "p-notes-3", "p-notes-4", "p-notes-5", "p-notes-6", "p-notes-7"],
        )
        self.assertEqual(NEIGHBOR_RADIUS, 3)
        self.assertTrue(all(row["book"] == "Harbor Notes" for row in window))
        edge = neighbor_passages("p-notes-1", sources)
        self.assertEqual([row["id"] for row in edge], ["p-notes-1", "p-notes-2", "p-notes-3", "p-notes-4"])
        self.assertNotIn("p-ledger-1", [row["id"] for row in edge])

    def test_collectors_cover_timeline_hierarchy_and_entity_claims(self):
        timeline_items = collect_timeline_items({
            "events": [
                {
                    "fact": "Mira Chen stored the brass key after the inventory count.",
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "document": "Harbor Notes",
                    "order": 1,
                    "status": "matched",
                    "members": ["p-notes-2"],
                    "span": {"passage_id": "p-notes-2"},
                },
                {
                    "fact": "Unmatched event",
                    "quote": "This paraphrased sentence is not present.",
                    "document": "Harbor Notes",
                    "order": 2,
                    "status": "mismatched",
                    "members": [],
                },
            ]
        })
        self.assertEqual(len(timeline_items), 1)
        self.assertEqual(timeline_items[0]["passage_id"], "p-notes-2")
        hierarchy_items = collect_hierarchy_items({
            "documents": [{
                "id": "harbor-notes",
                "title": "Harbor Notes",
                "summary": "The archive clerk stored and later released the brass key.",
                "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                "members": ["p-notes-2"],
                "main_plotline": {
                    "title": "Key custody",
                    "summary": "The brass key stays in the archive until release.",
                    "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                    "members": ["p-notes-4"],
                },
                "subplots": [{
                    "title": "Pier closure",
                    "summary": "The city closed the east pier during the winter storm.",
                    "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                    "members": ["p-notes-3"],
                }],
                "reversals": [{
                    "kind": "false_premise_disproven",
                    "title": "Missing key",
                    "premise": "The brass key was missing.",
                    "held_by": "Harbor City",
                    "reality": "The brass key remained in the locked archive drawer.",
                    "premise_quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "resolution_quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                    "premise_members": ["p-notes-2"],
                    "resolution_members": ["p-notes-4"],
                }],
                "chapters": [{
                    "id": "harbor-notes-ch-1",
                    "title": "Inventory",
                    "summary": "The clerk stored the brass key during inventory.",
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "members": ["p-notes-2"],
                    "scenes": [{
                        "id": "harbor-notes-ch-1-sc-1",
                        "title": "Drawer",
                        "summary": "Mira Chen stored the brass key in the archive drawer.",
                        "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                        "members": ["p-notes-2"],
                    }],
                }],
            }]
        })
        kinds = {item["kind"] for item in hierarchy_items}
        self.assertEqual(kinds, {"document", "plotline", "subplot", "reversal", "chapter", "scene"})
        entity_items = collect_entity_claim_items({
            "cards": [{
                "canonical_name": "Mira Chen",
                "claims": [{
                    "fact": "Mira Chen stored the brass key.",
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "document": "Harbor Notes",
                    "members": ["p-notes-2"],
                }],
            }]
        })
        self.assertEqual(entity_items[0]["kind"], "entity_claim")
        self.assertEqual(entity_items[0]["passage_id"], "p-notes-2")
        grounded_items = collect_entity_claim_items(
            {
                "cards": [{
                    "canonical_name": "Mira Chen",
                    "entity_class": "person",
                    "claims": [{
                        "fact": "Mira Chen stored the brass key.",
                        "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                        "document": "Harbor Notes",
                    }, {
                        "fact": "Unmatched claim",
                        "quote": "This paraphrased sentence is not present.",
                        "document": "Harbor Notes",
                    }],
                    "relationships": [{
                        "target": "Harbor City",
                        "relation": "works_for",
                        "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                        "document": "Harbor Notes",
                    }],
                }]
            },
            grounding={
                "quotes": [
                    {
                        "owner": "person:Mira Chen",
                        "kind": "claim",
                        "index": 0,
                        "status": "matched",
                        "span": {"passage_id": "p-notes-2"},
                    },
                    {
                        "owner": "person:Mira Chen",
                        "kind": "claim",
                        "index": 1,
                        "status": "mismatched",
                    },
                    {
                        "owner": "person:Mira Chen",
                        "kind": "relationship",
                        "index": 0,
                        "status": "matched",
                        "span": {"passage_id": "p-notes-3"},
                    },
                ]
            },
        )
        self.assertEqual({item["kind"] for item in grounded_items}, {"entity_claim", "entity_relationship"})
        self.assertEqual(len(grounded_items), 2)
        self.assertEqual(grounded_items[0]["passage_id"], "p-notes-2")
        self.assertEqual(grounded_items[1]["kind"], "entity_relationship")
        self.assertEqual(grounded_items[1]["passage_id"], "p-notes-3")

    def test_verify_resume_and_summary_metrics(self):
        items = collect_timeline_items({
            "events": [
                {
                    "fact": "Mira Chen stored the brass key after the inventory count.",
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "document": "Harbor Notes",
                    "order": 1,
                    "status": "matched",
                    "members": ["p-notes-2"],
                },
                {
                    "fact": "Harbor City opened the east pier during the winter storm.",
                    "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                    "document": "Harbor Notes",
                    "order": 2,
                    "status": "matched",
                    "members": ["p-notes-3"],
                },
                {
                    "fact": "The archive clerk painted the harbor lighthouse.",
                    "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                    "document": "Harbor Notes",
                    "order": 3,
                    "status": "matched",
                    "members": ["p-notes-4"],
                },
            ]
        })
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "verify.jsonl"
            client = FakeVerifyClient([
                json.dumps({"verdict": "supported", "reason": "The passage states the clerk stored the key."}),
                json.dumps({"verdict": "contradicted", "reason": "The passage says the pier was closed."}),
                json.dumps({"verdict": "contradicted", "reason": "The thinking pass still finds the opposite pier claim."}),
                json.dumps({"verdict": "unsupported", "reason": "The passages do not mention a lighthouse."}),
            ])
            first = run_verify(items=items, sources=self.sources, client=client, ledger_path=ledger)
            self.assertEqual(len(client.calls), 4)
            self.assertEqual(client.thinks, [False, False, True, False])
            self.assertEqual(first["supported"], 1)
            self.assertEqual(first["contradicted"], 1)
            self.assertEqual(first["unsupported"], 1)
            self.assertEqual(first["flagged_count"], 2)
            self.assertEqual(first["stage1_contradicted"], 1)
            self.assertEqual(first["stage2_adjudicated"], 1)
            self.assertAlmostEqual(first["supported_rate"], 1 / 3)
            self.assertIn("p-notes-2", client.calls[0][1]["content"])
            self.assertIn("neighbor", client.calls[0][1]["content"].casefold())
            contradicted = next(row for row in first["items"] if row["verdict"] == "contradicted")
            self.assertEqual(contradicted["stage1_verdict"], "contradicted")
            self.assertEqual(contradicted["stage2_verdict"], "contradicted")
            self.assertTrue(contradicted["adjudicated"])
            resumed = FakeVerifyClient([])
            second = run_verify(items=items, sources=self.sources, client=resumed, ledger_path=ledger)
            self.assertEqual(resumed.calls, [])
            self.assertEqual(first["supported"], second["supported"])
            self.assertEqual(len(second["flagged"]), 2)

    def test_parse_verdict_and_missing_passage(self):
        parsed = parse_verdict_payload('{"verdict": "supported", "reason": "stated in the passage"}')
        self.assertEqual(parsed["verdict"], "supported")
        with self.assertRaises(Exception):
            parse_verdict_payload('{"verdict": "maybe", "reason": "unclear"}')
        summary = summarize_verdicts([
            {"item_id": "a", "verdict": "supported", "reason": "ok"},
            {"item_id": "b", "verdict": "contradicted", "reason": "opposite", "claim": "x"},
        ])
        self.assertEqual(summary["flagged"][0]["item_id"], "b")
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "verify.jsonl"
            client = FakeVerifyClient([])
            result = run_verify(
                items=[{
                    "item_id": "timeline:missing",
                    "kind": "timeline_event",
                    "claim": "A clerk stored a key.",
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "document": "Harbor Notes",
                    "passage_id": "missing-passage",
                }],
                sources=self.sources,
                client=client,
                ledger_path=ledger,
            )
            self.assertEqual(client.calls, [])
            self.assertEqual(result["unsupported"], 1)
            self.assertEqual(result["flagged"][0]["item_id"], "timeline:missing")

    def test_cli_requires_confirm_and_inputs(self):
        with self.assertRaises(SystemExit):
            cli(["--passages", str(FIXTURE), "--ledger-dir", "/tmp", "--output-dir", "/tmp"])
        with self.assertRaises(SystemExit):
            cli([
                "--passages", str(FIXTURE),
                "--ledger-dir", "/tmp",
                "--output-dir", "/tmp",
                "--confirm-inference",
            ])

    def test_local_span_filter_skips_macro_summary_kinds(self):
        mixed = collect_timeline_items({
            "events": [{
                "fact": "Mira Chen stored the brass key after the inventory count.",
                "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                "document": "Harbor Notes",
                "order": 1,
                "status": "matched",
                "members": ["p-notes-2"],
            }]
        }) + collect_hierarchy_items({
            "documents": [{
                "id": "harbor-notes",
                "title": "Harbor Notes",
                "summary": "The archive clerk stored and later released the brass key.",
                "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                "members": ["p-notes-2"],
                "main_plotline": {
                    "title": "Key custody",
                    "summary": "The brass key stays in the archive until release.",
                    "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                    "members": ["p-notes-4"],
                },
                "chapters": [{
                    "id": "harbor-notes-ch-1",
                    "title": "Inventory",
                    "summary": "The clerk stored the brass key during inventory.",
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "members": ["p-notes-2"],
                    "scenes": [{
                        "id": "harbor-notes-ch-1-sc-1",
                        "title": "Drawer",
                        "summary": "Mira Chen stored the brass key in the archive drawer.",
                        "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                        "members": ["p-notes-2"],
                    }],
                }],
            }]
        })
        kinds = {item["kind"] for item in mixed}
        self.assertTrue({"document", "plotline", "chapter", "scene", "timeline_event"} <= kinds)
        local = filter_local_span_items(mixed)
        self.assertEqual({item["kind"] for item in local}, {"timeline_event", "scene"})
        self.assertEqual(set(LOCAL_SPAN_KINDS), {"timeline_event", "scene", "entity_claim", "entity_relationship"})
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "verify.jsonl"
            client = FakeVerifyClient([
                json.dumps({"verdict": "supported", "reason": "The passage states the clerk stored the key."}),
                json.dumps({"verdict": "supported", "reason": "The scene quote is stated in the passage."}),
            ])
            summary = run_verify(items=mixed, sources=self.sources, client=client, ledger_path=ledger)
            self.assertEqual(summary["total"], 2)
            self.assertEqual(len(client.calls), 2)
            self.assertEqual({row["kind"] for row in summary["items"]}, {"timeline_event", "scene"})
            self.assertTrue(summary["local_span_only"])

    def test_two_stage_verify_covers_entity_claims_and_relationships(self):
        items = collect_entity_claim_items({
            "cards": [{
                "canonical_name": "Mira Chen",
                "entity_class": "person",
                "claims": [{
                    "fact": "Mira Chen stored the brass key after the inventory count.",
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "document": "Harbor Notes",
                    "members": ["p-notes-2"],
                }],
                "relationships": [{
                    "target": "Harbor City",
                    "relation": "reported_to",
                    "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                    "document": "Harbor Notes",
                    "members": ["p-notes-3"],
                }],
            }]
        })
        self.assertEqual({item["kind"] for item in items}, {"entity_claim", "entity_relationship"})
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "verify.jsonl"
            client = FakeVerifyClient([
                json.dumps({"verdict": "supported", "reason": "The passage states the clerk stored the key."}),
                json.dumps({"verdict": "contradicted", "reason": "The passage says the pier was closed."}),
                json.dumps({"verdict": "supported", "reason": "The thinking pass finds the relationship wording is entailed."}),
            ])
            summary = run_verify(items=items, sources=self.sources, client=client, ledger_path=ledger)
            self.assertEqual(summary["total"], 2)
            self.assertEqual(client.thinks, [False, False, True])
            self.assertEqual(summary["supported"], 2)
            self.assertEqual(summary["stage1_contradicted"], 1)
            self.assertEqual(summary["stage2_adjudicated"], 1)
            self.assertEqual(summary["stage2_overturned"], 1)
            kinds = {row["kind"] for row in summary["items"]}
            self.assertEqual(kinds, {"entity_claim", "entity_relationship"})

    def test_two_stage_adjudication_runs_think_only_on_contradicted(self):
        items = collect_timeline_items({
            "events": [
                {
                    "fact": "Mira Chen stored the brass key after the inventory count.",
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    "document": "Harbor Notes",
                    "order": 1,
                    "status": "matched",
                    "members": ["p-notes-2"],
                },
                {
                    "fact": "Harbor City opened the east pier during the winter storm.",
                    "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                    "document": "Harbor Notes",
                    "order": 2,
                    "status": "matched",
                    "members": ["p-notes-3"],
                },
            ]
        })
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "verify.jsonl"
            client = FakeVerifyClient([
                json.dumps({"verdict": "supported", "reason": "The passage states the clerk stored the key."}),
                json.dumps({"verdict": "contradicted", "reason": "The first pass inverted the pier claim."}),
                json.dumps({"verdict": "supported", "reason": "The thinking pass recovered the closed-pier wording."}),
            ])
            summary = run_verify(items=items, sources=self.sources, client=client, ledger_path=ledger)
            self.assertEqual(client.thinks, [False, False, True])
            self.assertEqual(summary["supported"], 2)
            self.assertEqual(summary["contradicted"], 0)
            self.assertEqual(summary["stage1_contradicted"], 1)
            self.assertEqual(summary["stage2_adjudicated"], 1)
            self.assertEqual(summary["stage2_overturned"], 1)
            overturned = next(row for row in summary["items"] if row.get("adjudicated"))
            self.assertEqual(overturned["stage1_verdict"], "contradicted")
            self.assertEqual(overturned["stage2_verdict"], "supported")
            self.assertEqual(overturned["verdict"], "supported")
            self.assertTrue(overturned["adjudicated"])
            ledger_rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertTrue(any(row.get("needs_adjudication") for row in ledger_rows))
            self.assertTrue(any(row.get("stage") == 2 and row.get("think") is True for row in ledger_rows))


if __name__ == "__main__":
    unittest.main()
