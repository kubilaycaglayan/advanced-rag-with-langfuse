"""Offline Stage 3/4 teacher harness tests. No GPU, Ollama, llama-server, Langfuse, or Qdrant writes."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from app.entity_cards.teacher_extract import (
    corpus_system_prefix,
    llama_server_payload,
    teacher_messages,
)
from app.entity_cards.validation import source_inventory
from app.experiments.full_corpus_baseline import load_corpus_prompt
from app.indexing.teacher_summaries import (
    assemble_hierarchy,
    corpus_user_prompt,
    ground_document_summary,
    run_summaries,
    scene_collection_name,
    summary_user_prompt,
    validate_corpus_summary,
    validate_document_summary,
    write_summary_outputs,
)
from app.indexing.teacher_timeline import (
    LIVE_STREAM_NAME,
    dedupe_people,
    deduplicate_events,
    ground_timeline,
    merge_document_events,
    parse_timeline_json,
    run_timeline,
    timeline_target_key,
    timeline_user_prompt,
    validate_timeline_payload,
    write_timeline_outputs,
)

FIXTURE = Path("tests/fixtures/teacher_stage4/synthetic.json")
STAGE3_PATH = Path("docs/experiments/2026-12-24-teacher-generated/stage3/run_stage3_eval.py")
CORPUS_SPECIFIC = (
    "millennium",
    "salander",
    "blomkvist",
    "vanger",
    "zalachenko",
)


def _no_network(*_args, **_kwargs):
    raise AssertionError("offline test attempted network")


def load_stage3():
    spec = importlib.util.spec_from_file_location("run_stage3_eval", STAGE3_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, messages):
        self.calls.append(messages)
        if not self.replies:
            raise AssertionError("unexpected extra teacher call")
        return {"choices": [{"message": {"content": self.replies.pop(0)}}]}


class TeacherStage3Stage4Tests(unittest.TestCase):
    def setUp(self):
        self.socket_patch = patch.object(socket.socket, "connect", side_effect=_no_network)
        self.socket_patch.start()
        self.fixture = json.loads(FIXTURE.read_text())
        self.sources = source_inventory(self.fixture["passages"])
        self.stage3 = load_stage3()

    def tearDown(self):
        self.socket_patch.stop()

    def test_stage3_settings_require_teacher_index_and_allowed_models(self):
        settings = self.stage3.build_settings("ec2_deadbeef", None)
        self.assertEqual(settings["agent_model"], "qwen3:4b-instruct-2507-q4_K_M")
        self.assertEqual(settings["entity_index"], "ec2_deadbeef")
        fallback = self.stage3.build_settings("ec2_deadbeef", "qwen3:8b")
        self.assertEqual(fallback["agent_model"], "qwen3:8b")
        with self.assertRaises(ValueError):
            self.stage3.build_settings("legacy-snapshot")
        with self.assertRaises(ValueError):
            self.stage3.build_settings("ec2_deadbeef", "qwen4:35b-a3b")
        self.assertEqual(len(self.stage3.DATASETS), 4)
        self.assertEqual(self.stage3.DATASETS[0][0], "QA.csv")

    def test_stage3_refuses_live_eval_without_confirm(self):
        with self.assertRaises(SystemExit):
            self.stage3.main(["--entity-index", "ec2_deadbeef"])

    def test_stage3_compares_against_baseline_summary(self):
        baseline = {
            "stage": "1-4b-baseline",
            "datasets": [{
                "dataset_name": "QA.csv",
                "scores": {
                    "answer_correctness_v2": {"mean": 0.60},
                    "citation_support_v1": {"mean": 0.70},
                },
                "mean_latency_seconds": 2.5,
                "dataset_item_count": 2,
                "items": [],
            }],
            "aggregate": {
                "mean_correctness": 0.60,
                "mean_citation_support": 0.70,
                "mean_latency_seconds": 2.5,
            },
        }
        stage3 = {
            "datasets": [{
                "dataset_name": "QA.csv",
                "scores": {
                    "answer_correctness_v2": {"mean": 0.75},
                    "citation_support_v1": {"mean": 0.80},
                },
                "mean_latency_seconds": 2.0,
                "dataset_item_count": 2,
                "items": [],
            }],
            "aggregate": {
                "mean_correctness": 0.75,
                "mean_citation_support": 0.80,
                "mean_latency_seconds": 2.0,
            },
        }
        comparison = self.stage3.compare_to_baseline(stage3, baseline)
        self.assertAlmostEqual(comparison["datasets"][0]["correctness_delta"], 0.15)
        self.assertAlmostEqual(comparison["datasets"][0]["citation_support_delta"], 0.10)
        self.assertAlmostEqual(comparison["datasets"][0]["latency_delta_seconds"], -0.5)
        self.assertAlmostEqual(comparison["aggregate"]["correctness_delta"], 0.15)

    def test_prompts_are_corpus_agnostic_and_prefix_matches_freeze(self):
        prompts = [
            timeline_user_prompt(),
            timeline_user_prompt("Harbor Notes"),
            corpus_user_prompt(),
            summary_user_prompt("Harbor Notes"),
        ]
        for prompt in prompts:
            folded = prompt.casefold()
            for word in CORPUS_SPECIFIC:
                self.assertNotIn(word, folded)
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp)
            (corpus / "notes.txt").write_text("A clerk opened the archive before dawn.", encoding="utf-8")
            system_prompt, summary = load_corpus_prompt(corpus)
            reused, reused_summary = corpus_system_prefix(corpus)
            messages = teacher_messages(reused, timeline_user_prompt("notes"))
            self.assertEqual(messages[0]["content"].encode("utf-8"), system_prompt.encode("utf-8"))
            digest = hashlib.sha256(messages[0]["content"].encode("utf-8")).hexdigest()
            self.assertEqual(digest, summary["system_prompt_sha256"])
            self.assertEqual(reused_summary["system_prompt_sha256"], summary["system_prompt_sha256"])
            payload = llama_server_payload(messages, model="qwen4:35b-a3b", temperature=0, think="off")
            self.assertTrue(payload["cache_prompt"])
            self.assertEqual(payload["id_slot"], 0)
            self.assertNotIn("think", payload)
            self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})

    def test_timeline_resume_grounding_and_event_catalog(self):
        payload = validate_timeline_payload(self.fixture["timeline"])
        grounded = ground_timeline(payload["events"], self.sources)
        self.assertGreaterEqual(grounded["quote_match_rate"], 0.90)
        self.assertTrue(grounded["passed"])
        self.assertEqual(grounded["validation"], "quote-spans-v6")
        for row in grounded["catalog"]:
            self.assertEqual(set(row), {"fact", "people", "members"})
            self.assertTrue(row["members"])
            self.assertTrue(all(isinstance(name, str) for name in row["people"]))

        failing = json.loads(json.dumps(self.fixture["timeline"]))
        failing["events"][0]["quote"] = "This invented quotation is not present in the indexed passages at all."
        failed = ground_timeline(validate_timeline_payload(failing)["events"], self.sources)
        self.assertLess(failed["quote_match_rate"], 0.90)
        self.assertFalse(failed["passed"])

        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "Harbor Notes.txt").write_text(
                "Mira Chen stored the brass key in the archive drawer after the inventory count. "
                "Harbor City closed the east pier during the winter storm and posted a public notice.",
                encoding="utf-8",
            )
            harbor_payload = {
                "events": [
                    event for event in self.fixture["timeline"]["events"]
                    if event["document"] == "Harbor Notes"
                ]
            }
            ledger = Path(tmp) / "timeline.jsonl"
            client = FakeClient([json.dumps(harbor_payload)])
            first = run_timeline(corpus_dir=corpus, ledger_path=ledger, client=client)
            self.assertEqual(len(client.calls), 1)
            self.assertEqual(client.calls[0][0]["content"], corpus_system_prefix(corpus)[0])
            self.assertIn("Target document: Harbor Notes", client.calls[0][1]["content"])
            self.assertEqual(first["rows"][0]["target_key"], timeline_target_key("Harbor Notes"))
            resumed = FakeClient([])
            second = run_timeline(corpus_dir=corpus, ledger_path=ledger, client=resumed)
            self.assertEqual(resumed.calls, [])
            self.assertEqual(first["system_prompt_sha256"], second["system_prompt_sha256"])
            report = write_timeline_outputs(Path(tmp) / "out", first, self.sources)
            catalog = json.loads((Path(tmp) / "out" / "events.json").read_text())
            self.assertEqual(catalog[0]["fact"], first["events"][0]["fact"])
            self.assertTrue(report["passed"])
            self.assertTrue((Path(tmp) / "out" / "timeline-gate.json").exists())
            self.assertTrue((Path(tmp) / "out" / "timeline-grounded.json").exists())

    def test_summaries_resume_hierarchy_and_leave_qdrant_untouched(self):
        document = validate_document_summary(self.fixture["document_summary"], "Harbor Notes")
        corpus = validate_corpus_summary(self.fixture["corpus_summary"])
        grounded = ground_document_summary(document, self.sources)
        self.assertGreaterEqual(grounded["quote_match_rate"], 0.90)
        self.assertTrue(grounded["scenes"])
        self.assertTrue(all(scene["members"] for scene in grounded["scenes"]))
        hierarchy = assemble_hierarchy(corpus, [grounded["document"]])
        self.assertEqual(hierarchy["documents"][0]["title"], "Harbor Notes")
        self.assertTrue(hierarchy["documents"][0]["chapters"][0]["scenes"])
        self.assertTrue(scene_collection_name("fixture-teacher", "abc123").startswith("fixture-teacher_teacher_scenes_"))

        with tempfile.TemporaryDirectory() as tmp:
            corpus_dir = Path(tmp) / "corpus"
            corpus_dir.mkdir()
            (corpus_dir / "Harbor Notes.txt").write_text(
                "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                encoding="utf-8",
            )
            ledger = Path(tmp) / "summaries.jsonl"
            client = FakeClient([
                json.dumps(self.fixture["corpus_summary"]),
                json.dumps(self.fixture["document_summary"]),
            ])
            first = run_summaries(corpus_dir=corpus_dir, ledger_path=ledger, client=client)
            self.assertEqual(len(client.calls), 2)
            self.assertEqual(client.calls[0][0]["content"], corpus_system_prefix(corpus_dir)[0])
            resumed = FakeClient([])
            second = run_summaries(corpus_dir=corpus_dir, ledger_path=ledger, client=resumed)
            self.assertEqual(resumed.calls, [])
            self.assertEqual(first["system_prompt_sha256"], second["system_prompt_sha256"])
            report = write_summary_outputs(
                Path(tmp) / "out",
                first,
                self.sources,
                collection="fixture-teacher",
                build_id="abc123",
            )
            self.assertFalse(report["qdrant_write"])
            self.assertTrue(report["existing_collections_untouched"])
            self.assertTrue((Path(tmp) / "out" / "hierarchy.json").exists())
            self.assertTrue((Path(tmp) / "out" / "scenes.jsonl").exists())
            self.assertGreaterEqual(report["quote_match_rate"], 0.90)

    def test_stage4_config_matches_freeze(self):
        config = json.loads(Path("docs/experiments/2026-12-24-teacher-generated/stage4/config.json").read_text())
        self.assertEqual(config["llama_server_url"], "http://127.0.0.1:11437")
        self.assertEqual(config["model"], "qwen4:35b-a3b")
        self.assertEqual(config["slot_filename"], "qwen4-35b-a3b-corpus-slot0-nothink.bin")
        self.assertEqual(config["think"], "off")
        self.assertTrue(config["stream"])
        self.assertEqual(config["max_tokens"], 8192)
        self.assertEqual(config["repeat_penalty"], 1.05)
        self.assertEqual(config["max_attempts"], 4)
        payload = llama_server_payload(
            teacher_messages("SYSTEM PREFIX", timeline_user_prompt("Harbor Notes")),
            model="qwen4:35b-a3b",
            temperature=0,
            think="off",
            stream=True,
            max_tokens=8192,
            repeat_penalty=1.05,
        )
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["max_tokens"], 8192)
        self.assertEqual(payload["repeat_penalty"], 1.05)
        self.assertNotIn("think", payload)
        self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})

    def test_timeline_drops_invalid_quotes_and_preserves_utf8(self):
        payload = {
            "events": [
                {
                    "fact": "Åsa opened the archive.",
                    "people": ["Åsa Lind", "Åsa Lind", "  "],
                    "document": "Harbor Notes",
                    "chapter": "Opening",
                    "order": 1,
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                },
                {
                    "fact": "Empty quote event",
                    "people": ["Mira Chen"],
                    "document": "Harbor Notes",
                    "chapter": "",
                    "order": 2,
                    "quote": "",
                },
                {
                    "fact": "Too short quote event",
                    "people": ["Mira Chen"],
                    "document": "Harbor Notes",
                    "chapter": "",
                    "order": 3,
                    "quote": "too short",
                },
            ]
        }
        cleaned = validate_timeline_payload(payload, "Harbor Notes")
        self.assertEqual(len(cleaned["events"]), 1)
        self.assertEqual(cleaned["events"][0]["fact"], "Åsa opened the archive.")
        self.assertEqual(cleaned["events"][0]["people"], ["Åsa Lind"])
        self.assertEqual(cleaned["events"][0]["document"], "Harbor Notes")
        encoded = json.dumps(cleaned, ensure_ascii=False)
        self.assertIn("Åsa", encoded)
        self.assertNotIn("Ã", encoded)

    def test_timeline_per_document_merge_resume_and_dedup(self):
        northwind = {
            "events": [
                {
                    "fact": "Alex Rivera opened the brass key cabinet before dawn.",
                    "people": ["Alex Rivera", "Alex Rivera"],
                    "document": "Northwind Ledger",
                    "chapter": "Opening",
                    "order": 1,
                    "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                }
            ]
        }
        harbor = {
            "events": [
                {
                    "fact": "Mira Chen stored the brass key after the inventory count.",
                    "people": ["Mira Chen"],
                    "document": "Harbor Notes",
                    "chapter": "Inventory",
                    "order": 1,
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                },
                {
                    "fact": "mira chen stored the brass key after the inventory count.",
                    "people": ["Mira Chen", "Harbor City"],
                    "document": "Harbor Notes",
                    "chapter": "Inventory",
                    "order": 2,
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                },
                {
                    "fact": "Harbor City closed the east pier during the winter storm.",
                    "people": [],
                    "document": "Harbor Notes",
                    "chapter": "Storm",
                    "order": 3,
                    "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                },
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "Northwind Ledger.txt").write_text(
                "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                encoding="utf-8",
            )
            (corpus / "Harbor Notes.txt").write_text(
                "Mira Chen stored the brass key in the archive drawer after the inventory count. "
                "Harbor City closed the east pier during the winter storm and posted a public notice.",
                encoding="utf-8",
            )
            ledger = Path(tmp) / "timeline.jsonl"
            client = FakeClient([json.dumps(harbor), json.dumps(northwind)])
            first = run_timeline(corpus_dir=corpus, ledger_path=ledger, client=client)
            self.assertEqual(len(client.calls), 2)
            self.assertEqual(
                [row["target_key"] for row in first["rows"]],
                [timeline_target_key("Harbor Notes"), timeline_target_key("Northwind Ledger")],
            )
            self.assertEqual(first["events"][0]["document"], "Harbor Notes")
            self.assertEqual(first["events"][-1]["document"], "Northwind Ledger")
            facts = [event["fact"].casefold() for event in first["events"]]
            self.assertEqual(len(facts), len(set(facts)))
            self.assertEqual(len(first["events"]), 3)
            merged_people = next(
                event["people"] for event in first["events"]
                if "brass key after the inventory count" in event["fact"].casefold()
            )
            self.assertEqual(merged_people, ["Mira Chen", "Harbor City"])
            resumed = FakeClient([])
            second = run_timeline(corpus_dir=corpus, ledger_path=ledger, client=resumed)
            self.assertEqual(resumed.calls, [])
            self.assertEqual(first["events"], second["events"])
            report = write_timeline_outputs(Path(tmp) / "out", first, self.sources)
            self.assertTrue(report["passed"])
            catalog = json.loads((Path(tmp) / "out" / "events.json").read_text())
            self.assertTrue(all(row["members"] for row in catalog))
            self.assertEqual(len(catalog), len({(row["fact"], tuple(row["members"])) for row in catalog}))

    def test_timeline_fast_grounding_uses_prepared_inventory(self):
        payload = validate_timeline_payload(self.fixture["timeline"])
        with patch("app.indexing.teacher_timeline.prepare_inventory", wraps=__import__(
            "app.entity_cards.teacher_ground", fromlist=["prepare_inventory"]
        ).prepare_inventory) as prepared, patch(
            "app.indexing.teacher_timeline._ground_quote_items",
            wraps=__import__("app.entity_cards.teacher_ground", fromlist=["_ground_quote_items"])._ground_quote_items,
        ) as grounded_items:
            report = ground_timeline(payload["events"], self.sources, workers=2)
        self.assertTrue(prepared.called)
        self.assertTrue(grounded_items.called)
        self.assertGreaterEqual(report["quote_match_rate"], 0.90)
        self.assertTrue(all(row["members"] for row in report["catalog"]))

    def test_timeline_cli_requires_passages_and_wires_stream_settings(self):
        run_timeline_path = Path("docs/experiments/2026-12-24-teacher-generated/stage4/run_timeline.py")
        spec = importlib.util.spec_from_file_location("stage4_run_timeline", run_timeline_path)
        run_timeline_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run_timeline_mod)
        seen = []

        class RecordingClient:
            def __init__(self, *args, stream=True, think=None, max_tokens=None, repeat_penalty=None, **kwargs):
                seen.append({
                    "stream": stream,
                    "think": think,
                    "max_tokens": max_tokens,
                    "repeat_penalty": repeat_penalty,
                    "stream_log_path": str(kwargs.get("stream_log_path") or ""),
                })

        def fake_run_timeline(**kwargs):
            return {
                "system_prompt_sha256": "abc",
                "documents": [{"title": "Harbor Notes"}],
                "events": [],
                "dedup_dropped": 0,
            }

        def fake_write(output_dir, extracted, sources=None):
            return {"quote_match_rate": 1.0, "passed": True, "dedup_dropped": 0}

        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            passages = Path(tmp) / "passages.json"
            passages.write_text(json.dumps({"passages": self.fixture["passages"]}), encoding="utf-8")
            ledger_dir = Path(tmp) / "ledger"
            output_dir = Path(tmp) / "out"
            with patch("app.indexing.teacher_timeline.LlamaServerClient", RecordingClient), patch(
                "app.indexing.teacher_timeline.run_timeline", fake_run_timeline
            ), patch("app.indexing.teacher_timeline.write_timeline_outputs", fake_write):
                with self.assertRaises(SystemExit):
                    run_timeline_mod.main(["--corpus-dir", str(corpus), "--confirm-inference"])
                run_timeline_mod.main([
                    "--corpus-dir", str(corpus),
                    "--passages", str(passages),
                    "--ledger-dir", str(ledger_dir),
                    "--output-dir", str(output_dir),
                    "--confirm-inference",
                ])
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["stream"])
        self.assertEqual(seen[0]["think"], "off")
        self.assertEqual(seen[0]["max_tokens"], 8192)
        self.assertEqual(seen[0]["repeat_penalty"], 1.05)
        self.assertTrue(seen[0]["stream_log_path"].endswith(LIVE_STREAM_NAME))

    def test_dedupe_helpers_collapse_near_duplicate_events(self):
        events = [
            {
                "fact": "Mira Chen stored the brass key.",
                "people": ["Mira Chen", "mira chen"],
                "document": "Harbor Notes",
                "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
            },
            {
                "fact": "mira chen stored the brass key.",
                "people": ["Harbor City"],
                "document": "Harbor Notes",
                "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
            },
        ]
        merged, dropped = merge_document_events([("Harbor Notes", events)])
        self.assertEqual(dropped, 1)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["people"], ["Mira Chen", "Harbor City"])
        self.assertEqual(dedupe_people(["Mira Chen", "mira chen", "Harbor City"]), ["Mira Chen", "Harbor City"])
        self.assertEqual(len(deduplicate_events(events)), 1)

    def test_timeline_accepts_event_array_and_rejects_cross_document_quotes(self):
        parsed = parse_timeline_json(json.dumps(self.fixture["timeline"]["events"]))
        self.assertEqual(len(parsed["events"]), 3)
        prompt = timeline_user_prompt("Harbor Notes")
        self.assertIn("target document", prompt.casefold())
        self.assertIn("do not quote another document", prompt.casefold())
        self.assertIn("stop when that document ends", prompt.casefold())
        mixed = json.loads(json.dumps(self.fixture["timeline"]))
        mixed["events"][0]["document"] = "Harbor Notes"
        grounded = ground_timeline(validate_timeline_payload(mixed)["events"], self.sources)
        self.assertEqual(grounded["events"][0]["status"], "mismatched")
        self.assertEqual(grounded["events"][0]["error"], "quotation document mismatch")
        self.assertFalse(grounded["events"][0]["members"])


if __name__ == "__main__":
    unittest.main()
