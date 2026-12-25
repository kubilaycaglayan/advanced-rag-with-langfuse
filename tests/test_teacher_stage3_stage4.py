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
    LlamaServerClient,
    _parse_sse_stream,
    corpus_system_prefix,
    llama_server_payload,
    single_document_system_prefix,
    teacher_messages,
)
from app.entity_cards.validation import IncompleteWindow
from app.entity_cards.validation import source_inventory
from app.experiments.full_corpus_baseline import load_corpus_prompt
from app.indexing.teacher_summaries import (
    CHAPTER_BATCH_SIZE,
    LIVE_STREAM_NAME as SUMMARY_LIVE_STREAM_NAME,
    SUMMARY_QUOTE_WORD_MAX,
    TYPOGRAPHY_GROUNDING_NOTE,
    assemble_hierarchy,
    chapter_matches_selector,
    chapter_scene_batch_prompt,
    corpus_arcs_from_summaries_prompt,
    corpus_user_prompt,
    failed_grounding_quotes,
    ground_document_summary,
    ground_quote_list,
    honest_quote_match_rate as summary_honest_quote_match_rate,
    list_document_chapters,
    merge_document_hierarchies,
    parse_only_chapters,
    repairable_quotes,
    run_summaries,
    scene_collection_name,
    summary_repair_prompt,
    summary_user_prompt,
    synthesize_corpus_arcs,
    validate_corpus_summary,
    validate_document_summary,
    write_summary_outputs,
)
from app.indexing.teacher_timeline import (
    DOCUMENT_EVENT_MAX,
    DOCUMENT_EVENT_MIN,
    DOCUMENT_EVENT_TARGET_MAX,
    LIVE_STREAM_NAME,
    QUOTE_MATCH_GATE,
    assert_no_stray_scripts,
    dedupe_people,
    deduplicate_events,
    excerpt_words,
    failed_grounding_events,
    ground_timeline,
    honest_quote_match_rate,
    list_corpus_documents,
    merge_document_events,
    merge_per_document_timelines,
    merge_repaired_events,
    parse_timeline_json,
    repairable_timeline,
    run_timeline,
    stray_script_characters,
    timeline_repair_prompt,
    timeline_target_key,
    timeline_user_prompt,
    validate_timeline_payload,
    write_timeline_outputs,
)
from app.indexing.teacher_verify import entailment_user_prompt

FIXTURE = Path("tests/fixtures/teacher_stage4/synthetic.json")
STAGE3_PATH = Path("docs/experiments/2026-12-24-teacher-generated/stage3/run_stage3_eval.py")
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

    def test_stage3_filters_selected_items_by_item_id(self):
        selected = [
            {"dataset_name": "ds-a", "items": [{"id": "a1", "question": "q1"}, {"id": "a2", "question": "q2"}]},
            {"dataset_name": "ds-b", "items": [{"id": "b1", "question": "q3"}]},
        ]
        filtered = self.stage3.filter_selected_items(selected, ["a2"])
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["dataset_name"], "ds-a")
        self.assertEqual([item["id"] for item in filtered[0]["items"]], ["a2"])
        self.assertEqual(filtered[0]["warmup_item_id"], "a1")
        args = self.stage3.parse_args(["--entity-index", "ec2_deadbeef", "--item-id", "a2", "--item-id", "b1"])
        self.assertEqual(args.item_id, ["a2", "b1"])
        with self.assertRaises(ValueError):
            self.stage3.filter_selected_items(selected, ["missing-id"])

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
            timeline_user_prompt(
                "Harbor Notes",
                opening_excerpt="A clerk opened the archive before dawn.",
                closing_excerpt="The clerk locked the archive after dusk.",
            ),
            timeline_repair_prompt(
                "Harbor Notes",
                [{
                    "order": 2,
                    "reason": "quotation mismatch",
                    "fact": "The clerk stored the key.",
                    "quote": "A paraphrased sentence that is not verbatim.",
                }],
                kept_count=12,
                opening_excerpt="A clerk opened the archive before dawn.",
                closing_excerpt="The clerk locked the archive after dusk.",
            ),
            corpus_user_prompt(),
            summary_user_prompt("Harbor Notes"),
            summary_user_prompt(
                "Harbor Notes",
                opening_excerpt="A clerk opened the archive before dawn.",
                closing_excerpt="The clerk locked the archive after dusk.",
                include_chapter_outline=False,
            ),
            chapter_scene_batch_prompt(
                "Harbor Notes",
                ["Inventory"],
                opening_excerpt="A clerk opened the archive before dawn.",
                closing_excerpt="The clerk locked the archive after dusk.",
            ),
            summary_repair_prompt(
                [{
                    "owner": "harbor-notes-ch-1-sc-1",
                    "reason": "quotation mismatch",
                    "quote": "A paraphrased sentence that is not verbatim.",
                }],
                document_title="Harbor Notes",
                opening_excerpt="A clerk opened the archive before dawn.",
                closing_excerpt="The clerk locked the archive after dusk.",
            ),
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
            self.assertIn("=== DOCUMENT: Harbor Notes ===", client.calls[0][1]["content"])
            self.assertIn("=== END DOCUMENT: Harbor Notes ===", client.calls[0][1]["content"])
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
            macro = {
                key: value for key, value in self.fixture["document_summary"].items()
                if key != "chapters"
            }
            scene_batch = {"chapters": self.fixture["document_summary"]["chapters"]}
            client = FakeClient([
                json.dumps(self.fixture["corpus_summary"]),
                json.dumps(macro),
                json.dumps(scene_batch),
            ])
            first = run_summaries(
                corpus_dir=corpus_dir,
                ledger_path=ledger,
                client=client,
                sources=self.sources,
            )
            self.assertEqual(len(client.calls), 3)
            self.assertEqual(client.calls[0][0]["content"], corpus_system_prefix(corpus_dir)[0])
            self.assertIn("=== DOCUMENT: Harbor Notes ===", client.calls[1][1]["content"])
            self.assertIn("Do not return chapter or scene lists in this call.", client.calls[1][1]["content"])
            self.assertIn("Requested chapters:", client.calls[2][1]["content"])
            self.assertIn("1. Inventory", client.calls[2][1]["content"])
            self.assertNotIn("ALL chapters", client.calls[2][1]["content"])
            resumed = FakeClient([])
            second = run_summaries(
                corpus_dir=corpus_dir,
                ledger_path=ledger,
                client=resumed,
                sources=self.sources,
            )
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

    def test_timeline_boundary_anchors_use_document_excerpts(self):
        opening = (
            "Mira Chen stored the brass key in the archive drawer after the inventory count "
            "and logged the serial number before dawn."
        )
        closing = (
            "Harbor City closed the east pier during the winter storm and posted a public notice "
            "beside the locked archive gate."
        )
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "Harbor Notes.txt").write_text(f"{opening} {closing}", encoding="utf-8")
            documents = list_corpus_documents(corpus)
            self.assertEqual(documents[0]["title"], "Harbor Notes")
            self.assertEqual(documents[0]["opening_excerpt"], excerpt_words(f"{opening} {closing}"))
            self.assertEqual(documents[0]["closing_excerpt"], excerpt_words(f"{opening} {closing}", closing=True))
            prompt = timeline_user_prompt(
                documents[0]["title"],
                opening_excerpt=documents[0]["opening_excerpt"],
                closing_excerpt=documents[0]["closing_excerpt"],
            )
            self.assertIn("=== DOCUMENT: Harbor Notes ===", prompt)
            self.assertIn("=== END DOCUMENT: Harbor Notes ===", prompt)
            self.assertIn(documents[0]["opening_excerpt"], prompt)
            self.assertIn(documents[0]["closing_excerpt"], prompt)
            self.assertIn("strictly inside", prompt.casefold())
            system_prompt, summary = corpus_system_prefix(corpus)
            messages = teacher_messages(system_prompt, prompt)
            self.assertEqual(messages[0]["content"].encode("utf-8"), system_prompt.encode("utf-8"))
            self.assertEqual(
                hashlib.sha256(messages[0]["content"].encode("utf-8")).hexdigest(),
                summary["system_prompt_sha256"],
            )

    def _harbor_repair_fixture(self):
        harbor_quotes = [
            f"Harbor clerk {index:02d} stored brass key {index:02d} in archive drawer {index:02d} after count {index:02d}."
            for index in range(1, 25)
        ]
        northwind_quotes = [
            f"Northwind auditor {index:02d} sealed brass key cabinet {index:02d} after midnight inventory {index:02d}."
            for index in range(1, 21)
        ]
        passages = []
        sources_rows = []
        for index, quote in enumerate(northwind_quotes, start=1):
            row = {
                "id": f"p-ledger-{index}",
                "text": quote,
                "book": "Northwind Ledger",
                "book_file": "northwind-ledger.txt",
                "section": "s1",
                "paragraph": index,
                "paragraph_end": index,
                "part": 1,
                "part_end": 1,
            }
            passages.append(row)
            sources_rows.append(row)
        for index, quote in enumerate(harbor_quotes, start=1):
            row = {
                "id": f"p-notes-{index}",
                "text": quote,
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": index,
                "paragraph_end": index,
                "part": 1,
                "part_end": 1,
            }
            passages.append(row)
            sources_rows.append(row)
        return harbor_quotes, northwind_quotes, source_inventory(sources_rows)

    def test_timeline_targeted_repair_keeps_verified_events_and_honest_gate(self):
        harbor_quotes, northwind_quotes, sources = self._harbor_repair_fixture()
        initial_events = []
        for index in range(1, 13):
            initial_events.append({
                "fact": f"Harbor clerk {index:02d} stored a brass key after the count.",
                "people": ["Mira Chen", "Mira Chen"],
                "document": "Harbor Notes",
                "chapter": "Inventory",
                "order": index,
                "quote": harbor_quotes[index - 1],
            })
        initial_events.append({
            "fact": "Northwind auditor 01 sealed a brass key cabinet after midnight.",
            "people": ["Alex Rivera"],
            "document": "Harbor Notes",
            "chapter": "Opening",
            "order": 13,
            "quote": northwind_quotes[0],
        })
        initial_events.append({
            "fact": "Northwind auditor 02 sealed a brass key cabinet after midnight.",
            "people": ["Alex Rivera"],
            "document": "Harbor Notes",
            "chapter": "Opening",
            "order": 14,
            "quote": northwind_quotes[1],
        })
        for index in range(15, 21):
            initial_events.append({
                "fact": f"Harbor clerk {index:02d} stored a brass key after the count.",
                "people": ["Mira Chen"],
                "document": "Harbor Notes",
                "chapter": "Inventory",
                "order": index,
                "quote": f"This paraphrased harbor sentence {index:02d} is not present in the indexed passages.",
            })
        initial_payload = {"events": initial_events}
        cleaned = validate_timeline_payload(initial_payload, "Harbor Notes")
        initial_report = ground_timeline(cleaned["events"], sources)
        self.assertEqual(initial_report["total_quotes"], 20)
        self.assertEqual(initial_report["matched_quotes"], 12)
        self.assertAlmostEqual(initial_report["quote_match_rate"], 0.60)
        self.assertAlmostEqual(honest_quote_match_rate(initial_report), 12 / 20)
        self.assertTrue(repairable_timeline(cleaned, initial_report))
        failed = failed_grounding_events(initial_report)
        self.assertEqual(len(failed), 8)
        self.assertEqual(sum(1 for row in failed if row["reason"] == "quotation document mismatch"), 2)
        self.assertEqual(sum(1 for row in failed if row["reason"] == "quotation mismatch"), 6)
        dishonest_rate = initial_report["matched_quotes"] / initial_report["matched_quotes"]
        self.assertEqual(dishonest_rate, 1.0)
        self.assertLess(initial_report["quote_match_rate"], dishonest_rate)
        self.assertGreaterEqual(QUOTE_MATCH_GATE, 0.90)

        repair_events = []
        for index in range(13, 21):
            repair_events.append({
                "fact": f"Harbor clerk {index:02d} stored a brass key after the count.",
                "people": ["Mira Chen", "mira chen"],
                "document": "Harbor Notes",
                "chapter": "Inventory",
                "order": index,
                "quote": harbor_quotes[index - 1],
            })
        repair_payload = {"events": repair_events}

        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "Harbor Notes.txt").write_text(" ".join(harbor_quotes), encoding="utf-8")
            (corpus / "Northwind Ledger.txt").write_text(" ".join(northwind_quotes), encoding="utf-8")
            ledger = Path(tmp) / "timeline.jsonl"
            northwind_payload = {
                "events": [
                    {
                        "fact": f"Northwind auditor {index:02d} sealed a brass key cabinet after midnight.",
                        "people": ["Alex Rivera"],
                        "document": "Northwind Ledger",
                        "chapter": "Opening",
                        "order": index,
                        "quote": northwind_quotes[index - 1],
                    }
                    for index in range(1, 21)
                ]
            }
            client = FakeClient([
                json.dumps(initial_payload),
                json.dumps(repair_payload),
                json.dumps(northwind_payload),
            ])
            extracted = run_timeline(
                corpus_dir=corpus,
                ledger_path=ledger,
                client=client,
                sources=sources,
                max_attempts=1,
            )
            self.assertEqual(len(client.calls), 3)
            self.assertEqual(client.calls[0][0]["content"], client.calls[1][0]["content"])
            self.assertEqual(client.calls[1][0]["content"], client.calls[2][0]["content"])
            self.assertIn("Target document: Harbor Notes", client.calls[0][1]["content"])
            repair_prompt = client.calls[1][1]["content"]
            self.assertIn("quotation document mismatch", repair_prompt)
            self.assertIn("quotation mismatch", repair_prompt)
            self.assertIn(northwind_quotes[0], repair_prompt)
            failed_section = repair_prompt.split("Failed events:", 1)[1]
            self.assertNotIn(harbor_quotes[0], failed_section)
            self.assertIn("=== DOCUMENT: Harbor Notes ===", repair_prompt)
            self.assertIn("Target document: Northwind Ledger", client.calls[2][1]["content"])
            harbor_row = next(row for row in extracted["rows"] if row["target_key"] == timeline_target_key("Harbor Notes"))
            self.assertEqual(len(harbor_row["payload"]["events"]), 20)
            facts = [event["fact"] for event in harbor_row["payload"]["events"]]
            self.assertEqual(len(facts), len(set(facts)))
            for event in harbor_row["payload"]["events"]:
                self.assertEqual(event["people"], dedupe_people(event["people"]))
                self.assertEqual(event["document"], "Harbor Notes")
            grounded = ground_timeline(extracted["events"], sources)
            self.assertEqual(grounded["total_quotes"], grounded["matched_quotes"] + (grounded["total_quotes"] - grounded["matched_quotes"]))
            self.assertEqual(grounded["total_quotes"], len(grounded["events"]))
            self.assertGreaterEqual(grounded["quote_match_rate"], QUOTE_MATCH_GATE)
            self.assertAlmostEqual(grounded["quote_match_rate"], honest_quote_match_rate(grounded))
            self.assertTrue(grounded["passed"])
            self.assertTrue(all(row["members"] for row in grounded["catalog"]))
            self.assertEqual(len(grounded["catalog"]), grounded["matched_quotes"])

            merged = merge_repaired_events(
                [event for event in cleaned["events"] if event["quote"] in harbor_quotes[:12]],
                repair_events,
                "Harbor Notes",
            )
            self.assertEqual(len(merged), 20)
            self.assertEqual(merged[0]["order"], 1)
            self.assertEqual(merged[-1]["order"], 20)

    def test_timeline_honest_gate_counts_unmatched_quotes(self):
        harbor_quotes, northwind_quotes, sources = self._harbor_repair_fixture()
        events = []
        for index in range(1, 19):
            events.append({
                "fact": f"Harbor clerk {index:02d} stored a brass key after the count.",
                "people": ["Mira Chen"],
                "document": "Harbor Notes",
                "chapter": "Inventory",
                "order": index,
                "quote": harbor_quotes[index - 1],
            })
        events.append({
            "fact": "Northwind auditor 01 sealed a brass key cabinet after midnight.",
            "people": ["Alex Rivera"],
            "document": "Harbor Notes",
            "chapter": "Opening",
            "order": 19,
            "quote": northwind_quotes[0],
        })
        events.append({
            "fact": "Harbor clerk 20 stored a brass key after the count.",
            "people": ["Mira Chen"],
            "document": "Harbor Notes",
            "chapter": "Inventory",
            "order": 20,
            "quote": "This paraphrased harbor sentence 20 is not present in the indexed passages.",
        })
        report = ground_timeline(validate_timeline_payload({"events": events}, "Harbor Notes")["events"], sources)
        self.assertEqual(report["total_quotes"], 20)
        self.assertEqual(report["matched_quotes"], 18)
        self.assertAlmostEqual(report["quote_match_rate"], 0.90)
        self.assertEqual(len(report["events"]), 20)
        self.assertEqual(sum(1 for row in report["events"] if row.get("status") != "matched"), 2)
        self.assertEqual(len(report["catalog"]), 18)
        dropped_unmatched_rate = report["matched_quotes"] / report["matched_quotes"]
        self.assertEqual(dropped_unmatched_rate, 1.0)
        self.assertNotEqual(report["quote_match_rate"], dropped_unmatched_rate)
        self.assertTrue(report["passed"])
        self.assertGreaterEqual(DOCUMENT_EVENT_MIN, 20)

    def test_document_event_cap_allows_clean_overflow_while_prompt_targets_35(self):
        self.assertEqual(DOCUMENT_EVENT_MIN, 20)
        self.assertEqual(DOCUMENT_EVENT_TARGET_MAX, 35)
        self.assertEqual(DOCUMENT_EVENT_MAX, 45)
        prompt = timeline_user_prompt("Harbor Notes")
        self.assertIn("between 20 and 35", prompt)
        self.assertNotIn("between 20 and 45", prompt)
        repair = timeline_repair_prompt("Harbor Notes", [], kept_count=20)
        self.assertIn("20", repair)
        self.assertIn("35", repair)
        self.assertTrue(DOCUMENT_EVENT_MIN <= 42 <= DOCUMENT_EVENT_MAX)
        self.assertFalse(42 <= DOCUMENT_EVENT_TARGET_MAX)
        cleaned = {"events": [{"fact": f"event {index}"} for index in range(42)]}
        report = {"total_quotes": 42, "matched_quotes": 30, "quote_match_rate": 30 / 42}
        self.assertTrue(repairable_timeline(cleaned, report))
        too_many = {"events": [{"fact": f"event {index}"} for index in range(46)]}
        self.assertFalse(repairable_timeline(too_many, report))

    def test_stray_script_detector_is_source_aware(self):
        latin_source = "Mira Chen stored the brass key after the inventory count."
        swedish_source = "Björck öppnade dörren i Göteborg efter mötet."
        cjk_source = "The clerk copied the mark 绑 into the archive ledger."
        self.assertEqual(stray_script_characters("and 绑 binds the rope", latin_source), ["绑"])
        self.assertEqual(stray_script_characters("Björck öppnade dörren i Göteborg.", swedish_source), [])
        self.assertEqual(stray_script_characters("the mark 绑 stayed in the ledger", cjk_source), [])
        with self.assertRaises(IncompleteWindow):
            assert_no_stray_scripts({"summary": "and 绑 binds the rope"}, latin_source, field="summary")
        assert_no_stray_scripts({"summary": "Björck öppnade dörren."}, swedish_source, field="summary")
        assert_no_stray_scripts({"summary": "the mark 绑 stayed"}, cjk_source, field="summary")
        with self.assertRaises(IncompleteWindow):
            validate_timeline_payload(
                {
                    "events": [{
                        "fact": "Mira Chen stored the brass key 绑 after the inventory count.",
                        "people": ["Mira Chen"],
                        "document": "Harbor Notes",
                        "chapter": "Inventory",
                        "order": 1,
                        "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    }]
                },
                "Harbor Notes",
                latin_source,
            )

    def test_summary_prompts_are_bounded_and_use_document_boundaries(self):
        corpus_prompt = corpus_user_prompt()
        self.assertIn("corpus_main_plotline", corpus_prompt)
        self.assertIn("Do not return chapter or scene lists in this call.", corpus_prompt)
        self.assertNotIn("chapters", corpus_prompt.casefold().split("do not return chapter or scene lists")[0])
        macro = summary_user_prompt(
            "Harbor Notes",
            opening_excerpt="A clerk opened the archive before dawn.",
            closing_excerpt="The clerk locked the archive after dusk.",
            include_chapter_outline=False,
        )
        self.assertIn("=== DOCUMENT: Harbor Notes ===", macro)
        self.assertIn("=== END DOCUMENT: Harbor Notes ===", macro)
        self.assertIn("Opening excerpt: A clerk opened the archive before dawn.", macro)
        self.assertIn("Closing excerpt: The clerk locked the archive after dusk.", macro)
        self.assertIn("Do not return chapter or scene lists in this call.", macro)
        self.assertNotIn('"scenes"', macro)
        outline = summary_user_prompt("Harbor Notes", include_chapter_outline=True)
        self.assertIn("Do not include scenes in this call.", outline)
        batch = chapter_scene_batch_prompt("Harbor Notes", ["Inventory", "Release"])
        self.assertIn("1. Inventory", batch)
        self.assertIn("2. Release", batch)
        self.assertIn("between 2 and 4 concise scenes", batch)
        with self.assertRaises(ValueError):
            chapter_scene_batch_prompt("Harbor Notes", [f"Chapter {index}" for index in range(CHAPTER_BATCH_SIZE + 1)])
        self.assertEqual(CHAPTER_BATCH_SIZE, 3)
        chapters = list_document_chapters(self.sources, "Harbor Notes")
        self.assertEqual(chapters, ["Inventory"])

    def test_summary_deduplicates_subplots_chapters_and_scenes(self):
        payload = json.loads(json.dumps(self.fixture["document_summary"]))
        payload["subplots"].append({
            "title": "pier closure",
            "summary": "The city closed the east pier during the winter storm.",
            "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
        })
        payload["chapters"].append(json.loads(json.dumps(payload["chapters"][0])))
        payload["chapters"][0]["scenes"].append(json.loads(json.dumps(payload["chapters"][0]["scenes"][0])))
        cleaned = validate_document_summary(payload, "Harbor Notes")
        self.assertEqual(len(cleaned["subplots"]), 1)
        self.assertEqual(len(cleaned["chapters"]), 1)
        self.assertEqual(len(cleaned["chapters"][0]["scenes"]), 2)
        corpus = json.loads(json.dumps(self.fixture["corpus_summary"]))
        corpus["corpus_subplots"].append({
            "title": "winter closure",
            "summary": "Harbor City closed the east pier during the winter storm.",
            "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
        })
        cleaned_corpus = validate_corpus_summary(corpus)
        self.assertEqual(len(cleaned_corpus["corpus_subplots"]), 1)

    def test_summary_document_strict_multicore_grounding_and_honest_gate(self):
        document = validate_document_summary(self.fixture["document_summary"], "Harbor Notes")
        mixed = json.loads(json.dumps(document))
        mixed["quote"] = "Alex Rivera opened the brass key cabinet before dawn and logged the serial number."
        with patch("app.indexing.teacher_summaries.prepare_inventory", wraps=__import__(
            "app.entity_cards.teacher_ground", fromlist=["prepare_inventory"]
        ).prepare_inventory) as prepared, patch(
            "app.indexing.teacher_summaries._ground_quote_items",
            wraps=__import__("app.entity_cards.teacher_ground", fromlist=["_ground_quote_items"])._ground_quote_items,
        ) as grounded_items:
            report = ground_quote_list(
                [
                    {"owner": "harbor", "quote": mixed["quote"], "document": "Harbor Notes"},
                    {"owner": "ok", "quote": document["quote"], "document": "Harbor Notes"},
                ],
                self.sources,
                workers=2,
            )
        self.assertTrue(prepared.called)
        self.assertTrue(grounded_items.called)
        self.assertEqual(report["quotes"][0]["status"], "mismatched")
        self.assertEqual(report["quotes"][0]["error"], "quotation document mismatch")
        self.assertEqual(report["quotes"][1]["status"], "matched")
        grounded = ground_document_summary(mixed, self.sources, workers=2)
        self.assertEqual(grounded["total_quotes"], len(grounded["quotes"]))
        self.assertLess(grounded["matched_quotes"], grounded["total_quotes"])
        self.assertAlmostEqual(grounded["quote_match_rate"], grounded["matched_quotes"] / grounded["total_quotes"])
        self.assertAlmostEqual(grounded["quote_match_rate"], summary_honest_quote_match_rate(grounded))
        dropped_unmatched_rate = grounded["matched_quotes"] / grounded["matched_quotes"]
        self.assertEqual(dropped_unmatched_rate, 1.0)
        self.assertNotEqual(grounded["quote_match_rate"], dropped_unmatched_rate)
        self.assertFalse(grounded["document"]["members"])
        self.assertTrue(all(
            member in self.sources for member in grounded["document"]["chapters"][0]["members"]
        ))
        for chapter in grounded["document"]["chapters"]:
            for member in chapter.get("members") or []:
                self.assertEqual(self.sources[member]["book"], "Harbor Notes")
            for scene in chapter.get("scenes") or []:
                for member in scene.get("members") or []:
                    self.assertEqual(self.sources[member]["book"], "Harbor Notes")

    def test_summary_targeted_repair_keeps_verified_quotes_and_honest_gate(self):
        quotes = [
            {
                "owner": "harbor-notes",
                "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                "document": "Harbor Notes",
            },
            {
                "owner": "harbor-notes:main",
                "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                "document": "Harbor Notes",
            },
            {
                "owner": "harbor-notes:subplot:0",
                "quote": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                "document": "Harbor Notes",
            },
            {
                "owner": "harbor-notes-ch-1",
                "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                "document": "Harbor Notes",
            },
            {
                "owner": "harbor-notes-sc-1",
                "quote": "This paraphrased harbor sentence is not present in the indexed passages.",
                "document": "Harbor Notes",
            },
        ]
        initial = ground_quote_list(quotes, self.sources)
        self.assertEqual(initial["total_quotes"], 5)
        self.assertEqual(initial["matched_quotes"], 3)
        self.assertAlmostEqual(initial["quote_match_rate"], 0.60)
        self.assertTrue(repairable_quotes(initial))
        failed = failed_grounding_quotes(initial)
        self.assertEqual(len(failed), 2)
        self.assertEqual(sum(1 for row in failed if row["reason"] == "quotation document mismatch"), 1)
        dishonest_rate = initial["matched_quotes"] / initial["matched_quotes"]
        self.assertEqual(dishonest_rate, 1.0)
        self.assertLess(initial["quote_match_rate"], dishonest_rate)

        macro = {
            key: value for key, value in self.fixture["document_summary"].items()
            if key != "chapters"
        }
        bad_batch = json.loads(json.dumps({"chapters": self.fixture["document_summary"]["chapters"]}))
        bad_batch["chapters"][0]["scenes"][0]["quote"] = (
            "This paraphrased harbor sentence is not present in the indexed passages."
        )
        repair_payload = {
            "repairs": [
                {
                    "owner": bad_batch["chapters"][0]["scenes"][0]["id"],
                    "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                }
            ]
        }

        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "Harbor Notes.txt").write_text(
                "Mira Chen stored the brass key in the archive drawer after the inventory count. "
                "Harbor City closed the east pier during the winter storm and posted a public notice. "
                "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                encoding="utf-8",
            )
            ledger = Path(tmp) / "summaries.jsonl"
            client = FakeClient([
                json.dumps(self.fixture["corpus_summary"]),
                json.dumps(macro),
                json.dumps(bad_batch),
                json.dumps(repair_payload),
            ])
            extracted = run_summaries(
                corpus_dir=corpus,
                ledger_path=ledger,
                client=client,
                sources=self.sources,
                max_attempts=1,
            )
            self.assertEqual(len(client.calls), 4)
            self.assertEqual(client.calls[0][0]["content"], client.calls[3][0]["content"])
            repair_prompt = client.calls[3][1]["content"]
            self.assertIn("quotation mismatch", repair_prompt)
            self.assertIn("=== DOCUMENT: Harbor Notes ===", repair_prompt)
            failed_section = repair_prompt.split("Failed quotes:", 1)[1]
            self.assertNotIn(self.fixture["document_summary"]["quote"], failed_section)
            document = extracted["document_rows"][0]["payload"]
            self.assertEqual(document["chapters"][0]["scenes"][0]["quote"], repair_payload["repairs"][0]["quote"])
            report = write_summary_outputs(Path(tmp) / "out", extracted, self.sources)
            self.assertEqual(report["total_quotes"], report["matched_quotes"] + (report["total_quotes"] - report["matched_quotes"]))
            self.assertGreaterEqual(report["quote_match_rate"], 0.90)
            self.assertTrue(report["passed"])
            self.assertFalse(report["qdrant_write"])

    def test_summary_hierarchy_matches_visualizer_schema(self):
        document = validate_document_summary(self.fixture["document_summary"], "Harbor Notes")
        corpus = validate_corpus_summary(self.fixture["corpus_summary"])
        grounded = ground_document_summary(document, self.sources)
        corpus_grounded = write_summary_outputs
        with tempfile.TemporaryDirectory() as tmp:
            extracted = {
                "corpus_row": {"payload": corpus},
                "document_rows": [{"payload": document}],
            }
            report = write_summary_outputs(Path(tmp) / "out", extracted, self.sources)
            hierarchy = json.loads((Path(tmp) / "out" / "hierarchy.json").read_text())
            self.assertTrue(report["passed"])
            self.assertIn("corpus_main_plotline", hierarchy)
            self.assertIn("corpus_subplots", hierarchy)
            self.assertIn("corpus_reversals", hierarchy)
            self.assertTrue(hierarchy["documents"][0]["chapters"][0]["scenes"])
            self.assertTrue(hierarchy["documents"][0]["members"])

            server_path = Path("frontends/index-visualization/server.py")
            spec = importlib.util.spec_from_file_location("index_visualization_server_stage4b", server_path)
            server = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(server)

            class FakeCatalog:
                def __init__(self, passages):
                    self.passages = {row["id"]: row for row in passages}

                def references(self, members):
                    return [self.passages[member] for member in members]

            catalog = server.HierarchyCatalog(FakeCatalog(self.fixture["passages"]), Path(tmp) / "out" / "hierarchy.json")
            self.assertEqual(catalog.counts["documents"], 1)
            self.assertGreaterEqual(catalog.counts["chapters"], 1)
            self.assertGreaterEqual(catalog.counts["scenes"], 1)
            self.assertTrue(catalog.corpus_main_plotline["passages"])
            self.assertTrue(catalog.documents[0]["chapters"][0]["scenes"][0]["passages"])
            self.assertEqual(
                catalog.documents[0]["chapters"][0]["scenes"][0]["passages"][0]["book"],
                "Harbor Notes",
            )
        self.assertTrue(grounded["scenes"])
        self.assertIsNotNone(corpus_grounded)

    def test_summary_cli_requires_passages_and_wires_stream_settings(self):
        run_summaries_path = Path("docs/experiments/2026-12-24-teacher-generated/stage4/run_summaries.py")
        spec = importlib.util.spec_from_file_location("stage4_run_summaries", run_summaries_path)
        run_summaries_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run_summaries_mod)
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

        def fake_run_summaries(**kwargs):
            return {
                "system_prompt_sha256": "abc",
                "document_rows": [{"payload": {"title": "Harbor Notes"}}],
            }

        def fake_write(output_dir, extracted, sources=None, **kwargs):
            return {"quote_match_rate": 1.0, "passed": True, "qdrant_write": False}

        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            passages = Path(tmp) / "passages.json"
            passages.write_text(json.dumps({"passages": self.fixture["passages"]}), encoding="utf-8")
            ledger_dir = Path(tmp) / "ledger"
            output_dir = Path(tmp) / "out"
            with patch("app.indexing.teacher_summaries.LlamaServerClient", RecordingClient), patch(
                "app.indexing.teacher_summaries.run_summaries", fake_run_summaries
            ), patch("app.indexing.teacher_summaries.write_summary_outputs", fake_write):
                with self.assertRaises(SystemExit):
                    run_summaries_mod.main(["--corpus-dir", str(corpus), "--confirm-inference"])
                run_summaries_mod.main([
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
        self.assertTrue(seen[0]["stream_log_path"].endswith(SUMMARY_LIVE_STREAM_NAME))

    def test_single_document_prefix_and_low_think_sampling(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp)
            (corpus / "Harbor Notes.txt").write_text(
                "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                encoding="utf-8",
            )
            (corpus / "Northwind Ledger.txt").write_text(
                "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                encoding="utf-8",
            )
            prefix, summary = single_document_system_prefix(corpus, "Harbor Notes")
            self.assertTrue(prefix.startswith("=== DOCUMENT: Harbor Notes ==="))
            self.assertIn("=== END DOCUMENT: Harbor Notes ===", prefix)
            self.assertNotIn("=== DOCUMENT: Northwind Ledger ===", prefix)
            self.assertNotIn("Northwind Ledger", prefix)
            self.assertEqual(summary["document_count"], 1)
            self.assertTrue(summary["per_document"])
            full_prefix, _ = corpus_system_prefix(corpus)
            self.assertIn("=== DOCUMENT: Northwind Ledger ===", full_prefix)
            self.assertNotEqual(prefix, full_prefix)
        messages = teacher_messages("SINGLE DOCUMENT PREFIX", timeline_user_prompt("Harbor Notes"))
        payload = llama_server_payload(
            messages,
            model="qwen4:35b-a3b",
            temperature=1.0,
            think="low",
            frozen_prefix=False,
            max_tokens=12288,
            repeat_penalty=1.0,
            top_p=0.95,
            top_k=20,
        )
        self.assertEqual(payload["temperature"], 1.0)
        self.assertEqual(payload["top_p"], 0.95)
        self.assertEqual(payload["top_k"], 20)
        self.assertEqual(payload["repeat_penalty"], 1.0)
        self.assertEqual(payload["max_tokens"], 12288)
        self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": True})
        self.assertEqual(payload["reasoning_effort"], "low")
        self.assertNotIn("think", payload)
        frozen = llama_server_payload(messages, model="qwen4:35b-a3b", temperature=0, think="off")
        self.assertEqual(frozen["chat_template_kwargs"], {"enable_thinking": False})
        self.assertNotIn("reasoning_effort", frozen)
        prompt = entailment_user_prompt(
            claim="The clerk stored the key.",
            quote="Mira Chen stored the brass key in the archive drawer after the inventory count.",
            document="Harbor Notes",
            passages="[p-notes-2]\nMira Chen stored the brass key in the archive drawer after the inventory count.",
        )
        for word in CORPUS_SPECIFIC:
            self.assertNotIn(word, prompt.casefold())
            self.assertNotIn(word, prefix.casefold())

    def test_per_document_timeline_and_summaries_skip_cross_document_prefix(self):
        harbor_payload = {
            "events": [
                event for event in self.fixture["timeline"]["events"]
                if event["document"] == "Harbor Notes"
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "Harbor Notes.txt").write_text(
                "Mira Chen stored the brass key in the archive drawer after the inventory count. "
                "Harbor City closed the east pier during the winter storm and posted a public notice.",
                encoding="utf-8",
            )
            (corpus / "Northwind Ledger.txt").write_text(
                "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                encoding="utf-8",
            )
            prefix, _ = single_document_system_prefix(corpus, "Harbor Notes")
            ledger = Path(tmp) / "timeline.jsonl"
            client = FakeClient([json.dumps(harbor_payload)])
            extracted = run_timeline(
                corpus_dir=corpus,
                ledger_path=ledger,
                client=client,
                document_title="Harbor Notes",
            )
            self.assertEqual(len(client.calls), 1)
            self.assertEqual(client.calls[0][0]["content"], prefix)
            self.assertTrue(extracted["per_document"])
            self.assertEqual([row["title"] for row in extracted["documents"]], ["Harbor Notes"])
            self.assertNotIn("Northwind Ledger", client.calls[0][0]["content"])

            summaries_ledger = Path(tmp) / "summaries.jsonl"
            macro = {
                key: value for key, value in self.fixture["document_summary"].items()
                if key != "chapters"
            }
            scene_batch = {"chapters": self.fixture["document_summary"]["chapters"]}
            summary_client = FakeClient([
                json.dumps(macro),
                json.dumps(scene_batch),
            ])
            summaries = run_summaries(
                corpus_dir=corpus,
                ledger_path=summaries_ledger,
                client=summary_client,
                sources=self.sources,
                document_index=1,
            )
            self.assertEqual(len(summary_client.calls), 2)
            self.assertIsNone(summaries["corpus_row"])
            self.assertTrue(summaries["per_document"])
            self.assertEqual(summary_client.calls[0][0]["content"], prefix)
            self.assertNotIn("corpus_main_plotline", summary_client.calls[0][1]["content"])
            report = write_summary_outputs(Path(tmp) / "out", summaries, self.sources)
            hierarchy = json.loads((Path(tmp) / "out" / "hierarchy.json").read_text())
            self.assertNotIn("corpus_main_plotline", hierarchy)
            self.assertEqual(hierarchy["documents"][0]["title"], "Harbor Notes")
            self.assertGreaterEqual(report["quote_match_rate"], 0.90)

    def test_sse_reasoning_does_not_trip_repetition_breaker(self):
        repeated_reason = "The clerk reviews the same archive reasoning line before answering."
        self.assertGreaterEqual(len(" ".join(repeated_reason.split())), 40)
        lines = []
        for _ in range(6):
            chunk = json.dumps({"choices": [{"delta": {"reasoning_content": repeated_reason + "\n"}}]})
            lines.append(f"data: {chunk}")
        content = json.dumps({"events": [{"fact": "The clerk stored the key.", "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count."}]})
        lines.append(f"data: {json.dumps({'choices': [{'delta': {'content': content}}]})}")
        lines.append("data: [DONE]")

        class FakeSSEResponse:
            def __init__(self, sse_lines):
                self._lines = list(sse_lines)
                self.headers = {"Content-Type": "text/event-stream"}
                self.closed = False

            def iter_lines(self, decode_unicode=False):
                for line in self._lines:
                    yield line.encode("utf-8")

            def close(self):
                self.closed = True

        parsed = _parse_sse_stream(FakeSSEResponse(lines))
        self.assertEqual(parsed["choices"][0]["message"]["content"], content)
        self.assertIn(repeated_reason, parsed["choices"][0]["message"]["reasoning_content"])
        captured = {}

        def fake_post(url, json=None, timeout=None, stream=False):
            captured["json"] = json
            return type("Resp", (), {
                "raise_for_status": lambda self: None,
                "json": lambda self: {"choices": [{"message": {"content": "{}"}}]},
                "headers": {"Content-Type": "application/json"},
            })()

        client = LlamaServerClient(
            "http://llama.example:11437",
            post=fake_post,
            think="low",
            frozen_prefix=False,
            temperature=1.0,
            top_p=0.95,
            top_k=20,
            max_tokens=12288,
            repeat_penalty=1.0,
            stream=False,
        )
        client.complete(teacher_messages("PREFIX", "TASK"))
        self.assertEqual(captured["json"]["chat_template_kwargs"], {"enable_thinking": True})
        self.assertEqual(captured["json"]["reasoning_effort"], "low")
        self.assertEqual(captured["json"]["top_k"], 20)
        with self.assertRaises(IncompleteWindow):
            repeated = '{"topic": "Identity", "fact": "The clerk repeated the same archive warning line.", "quote": "same"}'
            breaker_lines = []
            for _ in range(4):
                breaker_lines.append(f"data: {json.dumps({'choices': [{'delta': {'content': repeated + chr(10)}}]})}")
            breaker_lines.append("data: [DONE]")
            _parse_sse_stream(FakeSSEResponse(breaker_lines))

    def test_summary_quote_ceiling_accepts_43_to_80_word_verbatim_quotes(self):
        def words(count):
            return " ".join(f"token{index}" for index in range(1, count + 1))

        self.assertEqual(SUMMARY_QUOTE_WORD_MAX, 80)
        for count in (43, 80):
            payload = json.loads(json.dumps(self.fixture["document_summary"]))
            payload["quote"] = words(count)
            cleaned = validate_document_summary(payload, "Harbor Notes")
            self.assertEqual(cleaned["quote"], words(count))
            self.assertEqual(len(cleaned["quote"].split()), count)
        too_long = json.loads(json.dumps(self.fixture["document_summary"]))
        too_long["quote"] = words(81)
        with self.assertRaises(IncompleteWindow):
            validate_document_summary(too_long, "Harbor Notes")
        prompts = [
            corpus_user_prompt(),
            summary_user_prompt("Harbor Notes"),
            chapter_scene_batch_prompt("Harbor Notes", ["Inventory"]),
        ]
        for prompt in prompts:
            self.assertIn("Target 8-25 words", prompt)
            self.assertIn("3-80 words is allowed", prompt)

    def test_list_document_chapters_skips_tiny_dividers_only_when_real_chapters_exist(self):
        tiny_fixture = list_document_chapters(self.sources, "Harbor Notes")
        self.assertEqual(tiny_fixture, ["Inventory"])
        long_text = "The clerk recorded the archive inventory before dawn and sealed the drawer. " * 30
        passages = [
            {
                "id": "p-divider",
                "text": "Part divider.",
                "book": "Harbor Notes",
                "chapter": "Part Divider",
                "section": "divider",
                "paragraph": 1,
            },
            {
                "id": "p-long-1",
                "text": long_text,
                "book": "Harbor Notes",
                "chapter": "Inventory",
                "section": "s1",
                "paragraph": 2,
            },
            {
                "id": "p-long-2",
                "text": long_text,
                "book": "Harbor Notes",
                "chapter": "Inventory",
                "section": "s1",
                "paragraph": 3,
            },
            {
                "id": "p-long-3",
                "text": long_text,
                "book": "Harbor Notes",
                "chapter": "Inventory",
                "section": "s1",
                "paragraph": 4,
            },
            {
                "id": "p-short-chapter",
                "text": "A short closing notice remained posted on the pier.",
                "book": "Harbor Notes",
                "chapter": "Closing Notice",
                "section": "s2",
                "paragraph": 5,
            },
        ]
        sources = source_inventory(passages)
        chapters = list_document_chapters(sources, "Harbor Notes")
        self.assertEqual(chapters, ["Inventory"])
        self.assertGreaterEqual(len(long_text), 1500)

    def test_summary_prompts_note_typography_normalization(self):
        prompts = [
            corpus_user_prompt(),
            summary_user_prompt("Harbor Notes"),
            summary_user_prompt("Harbor Notes", include_chapter_outline=False),
            chapter_scene_batch_prompt("Harbor Notes", ["Inventory"]),
        ]
        for prompt in prompts:
            self.assertIn(TYPOGRAPHY_GROUNDING_NOTE, prompt)
            folded = prompt.casefold()
            for word in CORPUS_SPECIFIC:
                self.assertNotIn(word, folded)

    def test_corpus_arcs_synthesis_and_unified_multidoc_merge(self):
        harbor = validate_document_summary(self.fixture["document_summary"], "Harbor Notes")
        northwind = {
            "id": "northwind-ledger",
            "title": "Northwind Ledger",
            "summary": "Northwind Ledger records the cabinet opening and the serial log.",
            "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
            "main_plotline": {
                "title": "Cabinet opening",
                "summary": "Alex Rivera opened the brass key cabinet before dawn.",
                "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
            },
            "subplots": [{
                "title": "Serial log",
                "summary": "The clerk logged the serial number after opening the cabinet.",
                "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
            }],
            "reversals": [],
            "chapters": [{
                "id": "northwind-ledger-ch-1",
                "title": "Opening",
                "summary": "Alex Rivera opened the brass key cabinet before dawn.",
                "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                "scenes": [
                    {
                        "id": "northwind-ledger-ch-1-sc-1",
                        "title": "Cabinet",
                        "summary": "Alex Rivera opened the brass key cabinet before dawn.",
                        "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                    },
                    {
                        "id": "northwind-ledger-ch-1-sc-2",
                        "title": "Serial",
                        "summary": "The clerk logged the serial number after opening the cabinet.",
                        "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                    },
                ],
            }],
        }
        northwind = validate_document_summary(northwind, "Northwind Ledger")
        prompt = corpus_arcs_from_summaries_prompt([harbor, northwind])
        self.assertIn("Verified per-document summaries:", prompt)
        self.assertIn("Harbor Notes", prompt)
        self.assertIn("Northwind Ledger", prompt)
        self.assertIn("Do not request or rely on raw full-corpus source text.", prompt)
        self.assertLess(len(prompt.split()), 8000)
        folded = prompt.casefold()
        for word in CORPUS_SPECIFIC:
            self.assertNotIn(word, folded)
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "Harbor Notes.txt").write_text(
                "Mira Chen stored the brass key in the archive drawer after the inventory count. "
                "Harbor City closed the east pier during the winter storm and posted a public notice. "
                "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                encoding="utf-8",
            )
            (corpus / "Northwind Ledger.txt").write_text(
                "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                encoding="utf-8",
            )
            harbor_path = Path(tmp) / "harbor.json"
            northwind_path = Path(tmp) / "northwind.json"
            harbor_path.write_text(json.dumps({"documents": [harbor]}), encoding="utf-8")
            northwind_path.write_text(json.dumps({"documents": [northwind]}), encoding="utf-8")
            ledger = Path(tmp) / "summaries.jsonl"
            client = FakeClient([json.dumps(self.fixture["corpus_summary"])])
            corpus_row = synthesize_corpus_arcs(
                documents=[harbor, northwind],
                ledger_path=ledger,
                client=client,
                sources=self.sources,
                source_text=(corpus / "Harbor Notes.txt").read_text(encoding="utf-8")
                + "\n"
                + (corpus / "Northwind Ledger.txt").read_text(encoding="utf-8"),
            )
            self.assertEqual(len(client.calls), 1)
            self.assertIn("Verified per-document summaries:", client.calls[0][1]["content"])
            self.assertNotEqual(client.calls[0][0]["content"], corpus_system_prefix(corpus)[0])
            merged = merge_document_hierarchies(
                corpus_dir=corpus,
                hierarchy_paths=[northwind_path, harbor_path],
                corpus_payload=corpus_row["payload"],
            )
            self.assertEqual(
                [row["payload"]["title"] for row in merged["document_rows"]],
                ["Harbor Notes", "Northwind Ledger"],
            )
            report = write_summary_outputs(Path(tmp) / "out", merged, self.sources)
            hierarchy = json.loads((Path(tmp) / "out" / "hierarchy.json").read_text())
            self.assertIn("corpus_main_plotline", hierarchy)
            self.assertEqual(len(hierarchy["documents"]), 2)
            self.assertGreaterEqual(report["quote_match_rate"], 0.90)
            chapter_ids = [
                chapter["id"]
                for document in hierarchy["documents"]
                for chapter in document["chapters"]
            ]
            scene_ids = [
                scene["id"]
                for document in hierarchy["documents"]
                for chapter in document["chapters"]
                for scene in chapter["scenes"]
            ]
            self.assertEqual(len(chapter_ids), len(set(chapter_ids)))
            self.assertEqual(len(scene_ids), len(set(scene_ids)))

            harbor_events = {
                "events": [
                    {
                        "fact": "Mira Chen stored the brass key after the inventory count.",
                        "people": ["Mira Chen", "Mira Chen"],
                        "document": "Harbor Notes",
                        "chapter": "Inventory",
                        "order": 1,
                        "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    },
                    {
                        "fact": "Mira Chen stored the brass key after the inventory count.",
                        "people": ["Mira Chen"],
                        "document": "Harbor Notes",
                        "chapter": "Inventory",
                        "order": 2,
                        "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                    },
                ]
            }
            northwind_events = {
                "events": [{
                    "fact": "Alex Rivera opened the brass key cabinet before dawn.",
                    "people": ["Alex Rivera", "alex rivera"],
                    "document": "Northwind Ledger",
                    "chapter": "Opening",
                    "order": 1,
                    "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                }]
            }
            harbor_timeline = Path(tmp) / "harbor-timeline.json"
            northwind_timeline = Path(tmp) / "northwind-timeline.json"
            harbor_timeline.write_text(json.dumps(harbor_events), encoding="utf-8")
            northwind_timeline.write_text(json.dumps(northwind_events), encoding="utf-8")
            merged_timeline = merge_per_document_timelines(
                corpus_dir=corpus,
                input_paths=[northwind_timeline, harbor_timeline],
                sources=self.sources,
            )
            facts = [event["fact"] for event in merged_timeline["events"]]
            self.assertEqual(len(facts), len(set(facts)))
            self.assertEqual(merged_timeline["events"][0]["document"], "Harbor Notes")
            self.assertEqual(merged_timeline["events"][-1]["document"], "Northwind Ledger")
            for event in merged_timeline["events"]:
                people = event.get("people") or []
                self.assertEqual(len(people), len({name.casefold() for name in people}))
            timeline_report = write_timeline_outputs(
                Path(tmp) / "timeline-out",
                merged_timeline,
                self.sources,
            )
            self.assertGreaterEqual(timeline_report["quote_match_rate"], 0.90)
            self.assertTrue((Path(tmp) / "timeline-out" / "events.json").exists())
            self.assertTrue((Path(tmp) / "timeline-out" / "timeline-grounded.json").exists())
            self.assertTrue((Path(tmp) / "timeline-out" / "timeline-gate.json").exists())

    def test_only_chapters_reuses_verified_macro_and_unselected_scenes(self):
        self.assertEqual(parse_only_chapters("31-32, CHAPTER 4"), ["31-32", "CHAPTER 4"])
        self.assertTrue(chapter_matches_selector("CHAPTER 31", ["31-32"]))
        self.assertTrue(chapter_matches_selector("CHAPTER 32", ["31-32"]))
        self.assertFalse(chapter_matches_selector("CHAPTER 30", ["31-32"]))
        reused = json.loads(json.dumps(self.fixture["document_summary"]))
        reused["chapters"].append({
            "id": "harbor-notes-ch-2",
            "title": "Release",
            "summary": "The brass key stayed locked until Mira Chen signed the release form.",
            "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
            "scenes": [
                {
                    "id": "harbor-notes-ch-2-sc-1",
                    "title": "Locked drawer",
                    "summary": "The brass key remained in the locked archive drawer.",
                    "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                },
                {
                    "id": "harbor-notes-ch-2-sc-2",
                    "title": "Signed release",
                    "summary": "Mira Chen signed the release form for the brass key.",
                    "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                },
            ],
        })
        replacement = {
            "chapters": [{
                "title": "Release",
                "summary": "Mira Chen signed the release form after the key stayed locked.",
                "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                "scenes": [
                    {
                        "title": "Release form",
                        "summary": "Mira Chen signed the release form for the brass key.",
                        "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                    },
                    {
                        "title": "Locked key",
                        "summary": "The brass key remained locked until the release form was signed.",
                        "quote": "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                    },
                ],
            }]
        }
        with tempfile.TemporaryDirectory() as tmp:
            corpus_dir = Path(tmp) / "corpus"
            corpus_dir.mkdir()
            (corpus_dir / "Harbor Notes.txt").write_text(
                "Mira Chen stored the brass key in the archive drawer after the inventory count. "
                "The brass key remained in the locked archive drawer until Mira Chen signed the release form.",
                encoding="utf-8",
            )
            reuse_path = Path(tmp) / "reuse.json"
            reuse_path.write_text(json.dumps({"documents": [reused]}), encoding="utf-8")
            ledger = Path(tmp) / "summaries.jsonl"
            client = FakeClient([json.dumps(replacement)])
            extracted = run_summaries(
                corpus_dir=corpus_dir,
                ledger_path=ledger,
                client=client,
                document_title="Harbor Notes",
                per_document=True,
                only_chapters=["Release"],
                reuse_hierarchy=reuse_path,
            )
            self.assertEqual(len(client.calls), 1)
            self.assertIn("Release", client.calls[0][1]["content"])
            self.assertNotIn("1. Inventory", client.calls[0][1]["content"])
            chapters = extracted["document_rows"][0]["payload"]["chapters"]
            self.assertEqual([chapter["title"] for chapter in chapters], ["Inventory", "Release"])
            self.assertEqual(chapters[0]["summary"], reused["chapters"][0]["summary"])
            self.assertEqual(chapters[1]["summary"], replacement["chapters"][0]["summary"])
            with self.assertRaises(ValueError):
                run_summaries(
                    corpus_dir=corpus_dir,
                    ledger_path=Path(tmp) / "missing-reuse.jsonl",
                    client=FakeClient([]),
                    document_title="Harbor Notes",
                    per_document=True,
                    only_chapters=["Release"],
                )


if __name__ == "__main__":
    unittest.main()
