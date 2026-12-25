"""Offline unit tests for cost-capped OpenAI cross-model fact auditor."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import tempfile
import unittest

from app.entity_cards.validation import source_inventory
from app.indexing.teacher_cross_audit import (
    CROSS_AUDIT_CORPUS_PROMPT,
    CROSS_AUDIT_DOCUMENT_PROMPT,
    BudgetExceeded,
    OpenAICrossAuditClient,
    build_proposed_diffs,
    cli,
    estimate_cost_usd,
    format_review_markdown,
    run_cross_corpus_arcs_audit,
    run_cross_document_audit,
)
from app.indexing.teacher_fullbook_audit import build_document_audit_batches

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


class FakeCrossClient:
    def __init__(self, replies: list[str], *, model: str = "gpt-5.6-luna", max_usd: float = 1.50):
        self.replies = list(replies)
        self.model = model
        self.max_usd = max_usd
        self.spent_usd = 0.0
        self.calls: list[dict] = []

    def complete(self, messages, *, prompt_cache_key=None):
        if self.spent_usd >= self.max_usd:
            raise BudgetExceeded("cap reached")
        self.calls.append({"messages": messages, "prompt_cache_key": prompt_cache_key})
        reply = self.replies.pop(0)
        call_usd = 0.05
        self.spent_usd += call_usd
        return {
            "content": reply,
            "finish_reason": "stop",
            "usage": {
                "prompt_tokens": 10000,
                "cached_tokens": 8000 if len(self.calls) > 1 else 0,
                "completion_tokens": 200,
                "reasoning_tokens": 50,
                "call_usd": call_usd,
                "cumulative_usd": round(self.spent_usd, 6),
            },
        }


class TeacherCrossAuditTests(unittest.TestCase):
    def setUp(self):
        self._orig_socket = socket.socket
        socket.socket = _no_network  # type: ignore[assignment]

    def tearDown(self):
        socket.socket = self._orig_socket  # type: ignore[assignment]

    def test_prompts_are_corpus_agnostic(self):
        combined = f"{CROSS_AUDIT_DOCUMENT_PROMPT}\n{CROSS_AUDIT_CORPUS_PROMPT}".casefold()
        for word in CORPUS_SPECIFIC:
            self.assertNotIn(word, combined)

    def test_cost_estimation_tiers_and_budget_cap(self):
        # gpt-5.6-luna short tier <= 272k
        short_usd = estimate_cost_usd(
            "gpt-5.6-luna",
            prompt_tokens=200_000,
            cached_tokens=180_000,
            completion_tokens=10_000,
        )
        # 20k*0.20 + 180k*0.02 + 10k*1.20 = 0.004 + 0.0036 + 0.012 = 0.0196
        self.assertAlmostEqual(short_usd, 0.0196, places=6)

        # gpt-5.6-luna long tier > 272k
        long_usd = estimate_cost_usd(
            "gpt-5.6-luna",
            prompt_tokens=300_000,
            cached_tokens=250_000,
            completion_tokens=10_000,
        )
        # 50k*0.40 + 250k*0.04 + 10k*1.80 = 0.02 + 0.01 + 0.018 = 0.048
        self.assertAlmostEqual(long_usd, 0.048, places=6)

        client = OpenAICrossAuditClient(api_key="sk-test", model="gpt-5.6-luna", max_usd=0.05, initial_spent_usd=0.05)
        with self.assertRaises(BudgetExceeded):
            client.complete([{"role": "user", "content": "hi"}])

    def test_document_cross_audit_review_and_audited_apply(self):
        doc_text = (
            "Sora Lin and Kael Lin were so alike they could have been twins, though Kael was Sora's cousin two years her junior. "
            "Captain Orin drove his skiff into the breakwater in despair, taking his own life before dawn."
        )
        sources = source_inventory([
            {"id": "p1", "document": "01_harbor", "chapter": "Ch 1", "index": 0, "text": doc_text},
        ])
        hierarchy = {
            "corpus_main_plotline": {"title": "Harbor", "summary": "Sora investigates Captain Orin's death."},
            "corpus_subplots": [],
            "corpus_reversals": [
                {
                    "title": "Hidden cousin",
                    "premise": "Locals believed Sora vanished at sea.",
                    "reality": "Sora swapped coats with her identical twin Kael after Sora killed Captain Orin.",
                }
            ],
            "documents": [{
                "id": "01_harbor",
                "title": "01_harbor",
                "summary": "Sora swapped coats with her identical twin Kael after Sora killed Captain Orin.",
                "chapters": [],
            }],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus_dir = root / "corpus"
            corpus_dir.mkdir()
            (corpus_dir / "01_harbor.txt").write_text(doc_text, encoding="utf-8")

            batches = build_document_audit_batches(document_title="01_harbor", hierarchy=hierarchy)
            client = FakeCrossClient([
                json.dumps({"findings": [{
                    "node_id": "document:01_harbor",
                    "error_class": "simile_literalization",
                    "wrong_excerpt": "her identical twin Kael after Sora killed Captain Orin",
                    "explanation": "Kael is Sora's cousin (two years younger), and Captain Orin took his own life.",
                    "disproving_quote": "Kael was Sora's cousin two years her junior. Captain Orin drove his skiff into the breakwater in despair, taking his own life",
                    "action": "rewrite",
                    "corrected_text": "Sora swapped coats with her cousin Kael, who was two years younger, after Captain Orin took his own life.",
                    "corrected_target": "",
                    "corrected_relation": "",
                    "corrected_qualification": "",
                }]})
            ])
            ledger = root / "cross-audit.jsonl"
            report = run_cross_document_audit(
                corpus_dir=corpus_dir,
                document_title="01_harbor",
                batches=batches,
                client=client,
                ledger_path=ledger,
                sources=sources,
                batch_kinds={"macro_summaries"},
            )
            self.assertEqual(report["verified_findings"], 1)
            self.assertAlmostEqual(report["total_usd"], 0.05, places=6)

            diffs = build_proposed_diffs(report["findings"], hierarchy=hierarchy)
            md = format_review_markdown(title="01_harbor", model="gpt-5.6-luna", spent_usd=report["total_usd"], diffs=diffs)
            self.assertIn("VERIFIED", md)
            self.assertIn("identical twin", md)

            # Corpus-arcs audit
            corpus_client = FakeCrossClient([
                json.dumps({"findings": [{
                    "node_id": "corpus:reversal:0:resolution",
                    "error_class": "simile_literalization",
                    "wrong_excerpt": "her identical twin Kael",
                    "explanation": "Kael was Sora's cousin, not twin, and Orin died by suicide.",
                    "disproving_quote": "Kael was Sora's cousin two years her junior.",
                    "action": "rewrite",
                    "corrected_text": "Sora swapped coats with her cousin Kael after Captain Orin took his own life.",
                    "corrected_target": "",
                    "corrected_relation": "",
                    "corrected_qualification": "",
                }]})
            ])
            corpus_report = run_cross_corpus_arcs_audit(
                corpus_dir=corpus_dir,
                hierarchy=hierarchy,
                sources=sources,
                client=corpus_client,
                ledger_path=root / "corpus-ledger.jsonl",
            )
            self.assertEqual(corpus_report["verified_findings"], 1)

            # Test two-step apply-report CLI with exclusion support
            h_path = root / "hierarchy.json"
            h_path.write_text(json.dumps(hierarchy), encoding="utf-8")
            rep_path = root / "report.json"
            rep_path.write_text(json.dumps(report), encoding="utf-8")
            out_dir = root / "applied"
            rc = cli([
                "--mode", "apply-report",
                "--report", str(rep_path),
                "--hierarchy", str(h_path),
                "--output-dir", str(out_dir),
            ])
            self.assertEqual(rc, 0)
            repaired_h = json.loads((out_dir / "hierarchy-repaired.json").read_text(encoding="utf-8"))
            self.assertIn("cousin Kael", repaired_h["documents"][0]["summary"])
            self.assertNotIn("identical twin", repaired_h["documents"][0]["summary"])

    def test_cli_requires_confirm_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                cli(["--mode", "document", "--output-dir", tmp])

    def test_alias_batch_and_drop_apply(self):
        from app.indexing.teacher_fullbook_audit import apply_audit_findings
        cards = {
            "cards": [{
                "payload": {
                    "canonical_name": "Orin Vance",
                    "entity_class": "person",
                    "aliases": [
                        {"name": "Captain Vance", "context": "title", "quote": "Captain Vance arrived."},
                        {"name": "Ferry Ghost", "context": "wrong person nickname", "quote": "Orin called Sora Ferry Ghost."},
                    ],
                    "claims": [],
                    "relationships": [],
                }
            }]
        }
        batches = build_document_audit_batches(
            document_title="01_harbor",
            cards_payload=cards,
            include_aliases=True,
        )
        self.assertEqual(len(batches), 1)
        node_ids = [it["node_id"] for it in batches[0]["items"]]
        self.assertIn("entity:Orin Vance:alias:1", node_ids)
        applied = apply_audit_findings(
            findings=[{
                "node_id": "entity:Orin Vance:alias:1",
                "error_class": "self_loop_or_misnaming",
                "wrong_excerpt": "Ferry Ghost",
                "explanation": "Ferry Ghost is Sora Lin's nickname, not Orin Vance's.",
                "disproving_quote": "Orin called Sora Ferry Ghost.",
                "action": "drop",
                "corrected_text": "",
                "corrected_target": "",
                "corrected_relation": "",
                "corrected_qualification": "",
                "quote_verified": True,
                "script_clean": True,
            }],
            cards_payload=cards,
            require_quote_verified=True,
        )
        self.assertEqual(applied["applied_count"], 1)
        rem_aliases = [a["name"] for a in applied["cards"]["cards"][0]["payload"]["aliases"]]
        self.assertEqual(rem_aliases, ["Captain Vance"])


if __name__ == "__main__":
    unittest.main()
