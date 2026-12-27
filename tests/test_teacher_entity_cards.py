"""Offline Stage 2 teacher entity-card tests. No GPU, Ollama, llama-server, or Qdrant."""
from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from app.corpus_config import corpus_id
from app.entity_cards.artifacts import load_artifact, resolve_artifact, verify_sources
from app.entity_cards.contract import CLASSES
from app.entity_cards.readers import card_payload, project
from app.entity_cards.teacher_extract import (
    DEFAULT_LLAMA_SERVER_URL,
    DEFAULT_SLOT_FILENAME,
    DEFAULT_TEACHER_MODEL,
    FREEZE_REASONING_EFFORT,
    LlamaServerClient,
    _parse_sse_stream,
    assert_frozen_kv_payload,
    QUOTE_WORD_MAX,
    QUOTE_WORD_MIN,
    corpus_system_prefix,
    deduplicate_roster,
    extract_json_text,
    llama_server_payload,
    merge_per_document_cards,
    pass1_target_key,
    run_ledger_call,
    run_pass1,
    run_pass2,
    safe_target_filename,
    select_pilot_entities,
    single_document_system_prefix,
    teacher_messages,
    validate_pass1_payload,
    validate_pass2_payload,
)
from app.entity_cards.teacher_gate import QUOTE_MATCH_GATE, score_pilot
from app.entity_cards.teacher_ground import (
    EntityResolver,
    build_roster_preview_artifact,
    build_teacher_artifact,
    build_entity_registry,
    build_document_neighborhood,
    build_document_entity_index,
    cards_to_windows,
    check_entity_attribution,
    ground_cards,
    ground_quote,
    load_pass1_roster,
    load_passages_file,
    normalize_entity_key,
    _extract_asserted_entities,
    _registry_lookup,
    _is_pronoun_only_quote,
)
from app.entity_cards.teacher_prompts import (
    ENTITY_QUOTE_WORD_MAX,
    PASS1_CLASS_LIMITS,
    PASS1_PER_DOCUMENT_CLASS_LIMITS,
    PASS1_USER_PROMPT,
    PASS2_PER_DOCUMENT_USER_PROMPT,
    PASS2_USER_PROMPT,
    TYPOGRAPHY_GROUNDING_NOTE,
    pass1_user_prompt,
    pass2_user_prompt,
    retry_user_prompt,
)
from app.entity_cards.validation import IncompleteWindow, source_inventory
from app.experiments.full_corpus_baseline import load_corpus_prompt

FIXTURE = Path("tests/fixtures/teacher_entity_cards/synthetic.json")
CORPUS_SPECIFIC_TERMS = (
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


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"http {self.status_code}")

    def json(self):
        return self._payload


class FakeSSEResponse:
    def __init__(self, lines, status_code=200, headers=None):
        self._lines = list(lines)
        self.status_code = status_code
        self.headers = headers or {"Content-Type": "text/event-stream"}
        self.closed = False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"http {self.status_code}")

    def iter_lines(self, decode_unicode=False):
        for line in self._lines:
            if decode_unicode and isinstance(line, bytes):
                yield line.decode("utf-8")
            elif not decode_unicode and isinstance(line, str):
                yield line.encode("utf-8")
            else:
                yield line

    def close(self):
        self.closed = True


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, messages):
        self.calls.append(messages)
        if not self.replies:
            raise AssertionError("unexpected extra teacher call")
        content = self.replies.pop(0)
        return {"choices": [{"message": {"content": content}}]}


def load_fixture():
    return json.loads(FIXTURE.read_text())


class TeacherEntityCardTests(unittest.TestCase):
    def setUp(self):
        self.socket_patch = patch.object(socket.socket, "connect", side_effect=_no_network)
        self.socket_patch.start()
        self.fixture = load_fixture()
        self.sources = source_inventory(self.fixture["passages"])

    def tearDown(self):
        self.socket_patch.stop()

    def test_extract_json_text_strips_same_line_fence_and_short_closer(self):
        fenced = '```json\n{"ok": true}\n```'
        self.assertEqual(extract_json_text(fenced), '{"ok": true}')
        same_line = '```json{\n  "repairs": []\n}`'
        self.assertEqual(extract_json_text(same_line), '{\n  "repairs": []\n}')
        self.assertEqual(json.loads(extract_json_text(same_line)), {"repairs": []})

    def test_prefix_sha256_parity_with_load_corpus_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp)
            (corpus / "notes.txt").write_text("A clerk opened the archive before dawn.", encoding="utf-8")
            system_prompt, summary = load_corpus_prompt(corpus)
            reused, reused_summary = corpus_system_prefix(corpus)
            messages = teacher_messages(reused, pass1_user_prompt("person"))
            self.assertEqual(messages[0]["role"], "system")
            self.assertEqual(messages[0]["content"], system_prompt)
            self.assertEqual(reused, system_prompt)
            digest = hashlib.sha256(messages[0]["content"].encode("utf-8")).hexdigest()
            self.assertEqual(digest, summary["system_prompt_sha256"])
            self.assertEqual(reused_summary["system_prompt_sha256"], summary["system_prompt_sha256"])
            self.assertEqual(messages[0]["content"].encode("utf-8"), system_prompt.encode("utf-8"))

    def test_llama_server_payload_keeps_cache_slot_and_prefix(self):
        messages = teacher_messages("SYSTEM PREFIX", "USER TASK")
        self.assertEqual(DEFAULT_SLOT_FILENAME, "qwen4-35b-a3b-corpus-slot0-nothink.bin")
        self.assertEqual(FREEZE_REASONING_EFFORT, "off")
        payload = llama_server_payload(
            messages, model=DEFAULT_TEACHER_MODEL, temperature=0, id_slot=0
        )
        self.assertTrue(payload["cache_prompt"])
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["id_slot"], 0)
        self.assertEqual(payload["messages"][0]["content"], "SYSTEM PREFIX")
        self.assertEqual(payload["temperature"], 0)
        self.assertNotIn("think", payload)
        self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})
        self.assertIs(payload["chat_template_kwargs"]["enable_thinking"], False)
        self.assertEqual(payload["model"], DEFAULT_TEACHER_MODEL)
        for compatible_think in ("off", False, "false", "0", "default", "freeze", None):
            aligned = llama_server_payload(
                messages, model=DEFAULT_TEACHER_MODEL, temperature=0, think=compatible_think, id_slot=0
            )
            self.assertNotIn("think", aligned)
            self.assertEqual(aligned["chat_template_kwargs"], {"enable_thinking": False})
            self.assertIs(aligned["chat_template_kwargs"]["enable_thinking"], False)
            unfrozen = llama_server_payload(
                messages,
                model=DEFAULT_TEACHER_MODEL,
                temperature=0,
                think=compatible_think,
                id_slot=0,
                frozen_prefix=False,
            )
            self.assertNotIn("think", unfrozen)
            self.assertEqual(unfrozen["chat_template_kwargs"], {"enable_thinking": False})
        non_stream = llama_server_payload(
            messages, model=DEFAULT_TEACHER_MODEL, temperature=0, think="off", id_slot=0, stream=False
        )
        self.assertFalse(non_stream["stream"])

    def test_frozen_prefix_rejects_thinking_on(self):
        messages = teacher_messages("SYSTEM PREFIX", "USER TASK")
        for incompatible_think in ("high", "on", "true", True, "low"):
            with self.assertRaises(ValueError):
                llama_server_payload(
                    messages, model=DEFAULT_TEACHER_MODEL, temperature=0, think=incompatible_think, id_slot=0
                )
        for bad_payload in (
            {"cache_prompt": False, "chat_template_kwargs": {"enable_thinking": False}},
            {"cache_prompt": True},
            {"cache_prompt": True, "chat_template_kwargs": {"enable_thinking": True}},
            {"cache_prompt": True, "chat_template_kwargs": {"enable_thinking": 0}},
            {"cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "high"}},
            {"cache_prompt": True, "think": False, "chat_template_kwargs": {"enable_thinking": False}},
        ):
            with self.assertRaises(ValueError):
                assert_frozen_kv_payload(bad_payload)
        assert_frozen_kv_payload({
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
        })

    def test_pass1_and_pass2_resume_without_another_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "notes.txt").write_text("A clerk opened the archive before dawn.", encoding="utf-8")
            ledger = Path(tmp) / "pass1.jsonl"
            replies = []
            for entity_class in CLASSES:
                replies.append(json.dumps({"entity_class": entity_class, "entities": []}))
            client = FakeClient(replies)
            first = run_pass1(corpus_dir=corpus, ledger_path=ledger, client=client)
            self.assertEqual(len(client.calls), 7)
            second_client = FakeClient([])
            second = run_pass1(corpus_dir=corpus, ledger_path=ledger, client=second_client)
            self.assertEqual(second_client.calls, [])
            self.assertEqual(first["system_prompt_sha256"], second["system_prompt_sha256"])

            roster = [{
                "canonical_name": "Alex Rivera",
                "entity_class": "person",
                "aliases": ["Rivera"],
            }]
            card = {
                "canonical_name": "Alex Rivera",
                "entity_class": "person",
                "aliases": [],
                "claims": [],
                "relationships": [],
            }
            pass2_ledger = Path(tmp) / "pass2.jsonl"
            pass2_client = FakeClient([json.dumps(card)])
            run_pass2(corpus_dir=corpus, ledger_path=pass2_ledger, client=pass2_client, roster=roster, pilot_count=1)
            self.assertEqual(len(pass2_client.calls), 1)
            resumed = FakeClient([])
            run_pass2(corpus_dir=corpus, ledger_path=pass2_ledger, client=resumed, roster=roster, pilot_count=1)
            self.assertEqual(resumed.calls, [])
            self.assertEqual(pass2_client.calls[0][0]["content"], corpus_system_prefix(corpus)[0])

    def test_retry_on_parse_error_then_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.jsonl"
            system_prompt = "SYSTEM PREFIX"
            user_prompt = pass1_user_prompt("person")
            valid = json.dumps({"entity_class": "person", "entities": []})
            client = FakeClient(["not-json", valid])
            row = run_ledger_call(
                ledger_path=ledger,
                target_key=pass1_target_key("person"),
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                client=client,
                validator=lambda payload: validate_pass1_payload(payload, "person"),
            )
            self.assertEqual(row["status"], "success")
            self.assertEqual(len(client.calls), 2)
            self.assertEqual(client.calls[0][0]["content"], system_prompt)
            self.assertEqual(client.calls[1][0]["content"], system_prompt)
            self.assertEqual(len(client.calls[1]), 3)

    def test_pilot_selection_covers_classes(self):
        selected = select_pilot_entities(self.fixture["roster"], 8)
        self.assertEqual(len(selected), 8)
        self.assertEqual({row["entity_class"] for row in selected}, set(CLASSES))

    def test_pass1_class_limits_and_bounded_prompt_are_corpus_agnostic(self):
        expected_limits = {
            "person": 40,
            "organization": 15,
            "place": 15,
            "event": 15,
            "object": 10,
            "publication": 8,
            "unknown": 5,
        }
        self.assertEqual(set(PASS1_CLASS_LIMITS), set(CLASSES))
        self.assertEqual(PASS1_CLASS_LIMITS, expected_limits)
        self.assertEqual(sum(PASS1_CLASS_LIMITS.values()), 108)

        for entity_class in CLASSES:
            prompt = pass1_user_prompt(entity_class)
            cap = PASS1_CLASS_LIMITS[entity_class]
            self.assertIn(f"Include at most {cap} entities for the requested class", prompt)
            self.assertIn(f"Requested class: {entity_class}", prompt)
            self.assertNotIn("{max_entities}", prompt)
            self.assertNotIn("{entity_class}", prompt)
            self.assertNotIn("Include every distinct named entity", prompt)
            self.assertIn("ordered from most central to least central", prompt)
            self.assertIn("nicknames, aliases, titles, code names, or alternate identities", prompt)
            self.assertIn("collide with another distinct entity", prompt)
            self.assertIn("Omit minor one-off background mentions", prompt)
            self.assertIn("keyword/passage search", prompt)
            for schema_key in ('"entity_class"', '"entities"', '"canonical_name"', '"aliases"', '"disambiguation"', '"documents"'):
                self.assertIn(schema_key, prompt)
            folded = prompt.casefold()
            for term in CORPUS_SPECIFIC_TERMS:
                self.assertNotIn(term, folded)

        for template in (PASS1_USER_PROMPT, PASS2_USER_PROMPT):
            folded = template.casefold()
            for term in CORPUS_SPECIFIC_TERMS:
                self.assertNotIn(term, folded)

        with self.assertRaises(ValueError):
            pass1_user_prompt("not_a_class")

    def test_pass2_prompt_is_corpus_agnostic_and_filled(self):
        prompt = pass2_user_prompt("Alex Rivera", "person", ["Rivera"])
        self.assertIn("Target entity: Alex Rivera (person)", prompt)
        self.assertIn("Known aliases from roster: Rivera", prompt)
        self.assertIn("exact 3-40 word verbatim quote", prompt)
        self.assertIn("at most 10 distinct aliases", prompt)
        self.assertIn("at most 25 highest-value claims", prompt)
        self.assertIn("at most 15 key relationships", prompt)
        self.assertIn("character-for-character from the corpus", prompt)
        self.assertIn("exact contiguous phrase copied directly from the corpus", prompt)
        self.assertIn("every alias quote must literally contain that alias as written in the corpus", prompt)
        self.assertIn("Never paraphrase, condense, or invent dialogue", prompt)
        self.assertIn("Never use a bare document title as an alias quote", prompt)
        self.assertEqual(QUOTE_WORD_MIN, 3)
        self.assertEqual(QUOTE_WORD_MAX, 40)
        validate_pass2_payload(self.fixture["cards"][0], "Alex Rivera", "person")

    def test_quote_grounding_exact_typographic_and_document_disambiguation(self):
        unique = ground_quote(
            "Mira Chen stored the brass key in the archive drawer after the inventory count.",
            self.sources,
            "Harbor Notes",
        )
        self.assertEqual(unique["status"], "matched")
        self.assertEqual(unique["span"]["passage_id"], "p-notes-2")
        self.assertEqual(
            self.sources["p-notes-2"]["text"][unique["span"]["start"]:unique["span"]["end"]],
            unique["span"]["quote"],
        )

        typographic = ground_quote('The clerk said, "Call me Rivera," after the night shift ended at the harbor office.', self.sources)
        self.assertEqual(typographic["status"], "matched")
        self.assertEqual(typographic["span"]["passage_id"], "p-ledger-2")
        self.assertEqual(typographic["span"]["normalization"], "unicode_quotes")
        self.assertEqual(
            self.sources["p-ledger-2"]["text"][typographic["span"]["start"]:typographic["span"]["end"]],
            typographic["span"]["quote"],
        )

        two_hit = ground_quote(
            "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
            self.sources,
        )
        self.assertEqual(two_hit["status"], "matched")
        self.assertEqual(two_hit["span"]["passage_id"], "p-ledger-1")
        self.assertEqual(two_hit["candidate_count"], 2)
        self.assertEqual(
            self.sources["p-ledger-1"]["text"][two_hit["span"]["start"]:two_hit["span"]["end"]],
            two_hit["span"]["quote"],
        )

        disambiguated = ground_quote(
            "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
            self.sources,
            "Harbor Notes",
        )
        self.assertEqual(disambiguated["status"], "matched")
        self.assertEqual(disambiguated["span"]["passage_id"], "p-notes-1")

        repeated = ground_quote("The night watch repeated the same warning twice.", self.sources, "Northwind Ledger")
        self.assertEqual(repeated["status"], "matched")
        self.assertEqual(repeated["span"]["passage_id"], "p-ledger-4")
        self.assertEqual(repeated["span"]["start"], 0)
        self.assertEqual(repeated["candidate_count"], 2)

        missing = ground_quote("This sentence does not appear in any indexed passage text.", self.sources)
        self.assertEqual(missing["status"], "mismatched")

    def test_full_round_trip_entity_claims_v2_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            built = build_teacher_artifact(
                cards=self.fixture["cards"],
                sources=self.sources,
                root=Path(tmp),
                collection=self.fixture["collection"],
                corpus=corpus_id(),
                corpus_checksum=self.fixture["corpus_checksum"],
                roster=self.fixture["roster"],
            )
            artifact_id = built["manifest"]["artifact_id"]
            self.assertTrue(artifact_id.startswith("ec2_"))
            manifest = resolve_artifact(
                artifact_id,
                root=tmp,
                collection=self.fixture["collection"],
                corpus_checksum=self.fixture["corpus_checksum"],
            )
            loaded_manifest, data = load_artifact(
                artifact_id,
                root=tmp,
                collection=self.fixture["collection"],
                corpus_checksum=self.fixture["corpus_checksum"],
            )
            verify_sources(data, self.sources)
            projected = project(loaded_manifest, data)
            self.assertEqual(projected["format"], "entity-claims-v2")
            self.assertTrue(projected["cards"])
            self.assertGreaterEqual(built["grounding"]["quote_match_rate"], QUOTE_MATCH_GATE)
            self.assertEqual(manifest["schema"], "entity-claims-v2")

    def test_pilot_gate_pass_and_fail_thresholds(self):
        passing = score_pilot(cards=self.fixture["cards"], sources=self.sources)
        self.assertGreaterEqual(passing["quote_match_rate"], 0.90)
        self.assertTrue(passing["passed"])
        self.assertEqual(passing["total_quotes"], passing["matched_quotes"])

        failing_cards = json.loads(json.dumps(self.fixture["cards"]))
        failing_cards[0]["claims"][0]["quote"] = "This invented quotation is not present in the indexed passages at all."
        failing_cards[1]["claims"][0]["quote"] = "Another invented quotation that cannot match any stored passage."
        failing = score_pilot(cards=failing_cards, sources=self.sources, gate=0.90)
        self.assertLess(failing["quote_match_rate"], 0.90)
        self.assertFalse(failing["passed"])
        self.assertGreater(failing["mismatched_quotes"], 0)
        self.assertTrue(failing["per_entity"])

        with tempfile.TemporaryDirectory() as tmp:
            built = build_teacher_artifact(
                cards=self.fixture["cards"],
                sources=self.sources,
                root=Path(tmp),
                collection=self.fixture["collection"],
                corpus=corpus_id(),
                corpus_checksum=self.fixture["corpus_checksum"],
                roster=self.fixture["roster"],
            )
            scored = score_pilot(
                cards=self.fixture["cards"],
                sources=self.sources,
                artifact_id=built["manifest"]["artifact_id"],
                root=tmp,
                collection=self.fixture["collection"],
                corpus_checksum=self.fixture["corpus_checksum"],
            )
            self.assertTrue(scored["schema_artifact_validation"]["ok"])
            self.assertTrue(scored["passed"])

    def test_grounder_dry_run_fixture_loader(self):
        inventory = load_passages_file(FIXTURE)
        grounding = ground_cards(self.fixture["cards"], inventory["sources"])
        self.assertGreaterEqual(grounding["quote_match_rate"], 0.90)
        self.assertEqual(grounding["ambiguous_quotes"], 0)
        self.assertEqual(grounding["mismatched_quotes"], 0)

    def test_client_posts_to_chat_completions_without_live_server(self):
        captured = {}

        def fake_post(url, json=None, timeout=None):
            captured["url"] = url
            captured["json"] = json
            captured["timeout"] = timeout
            return FakeResponse({"choices": [{"message": {"content": "{}"}}]})

        client = LlamaServerClient(
            "http://llama.example:11437",
            model=DEFAULT_TEACHER_MODEL,
            temperature=0,
            post=fake_post,
        )
        self.assertEqual(client.think, "off")
        self.assertEqual(client.slot_filename, "qwen4-35b-a3b-corpus-slot0-nothink.bin")
        client.complete(teacher_messages("SYSTEM PREFIX", "USER TASK"))
        self.assertEqual(captured["url"], "http://llama.example:11437/v1/chat/completions")
        self.assertEqual(captured["timeout"], (10, None))
        self.assertTrue(captured["json"]["cache_prompt"])
        self.assertEqual(captured["json"]["id_slot"], 0)
        self.assertEqual(captured["json"]["messages"][0]["content"], "SYSTEM PREFIX")
        self.assertNotIn("think", captured["json"])
        self.assertEqual(captured["json"]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(DEFAULT_LLAMA_SERVER_URL, "http://127.0.0.1:11437")

    def test_client_timeout_defaults_unlimited_and_respects_explicit_values(self):
        timeouts = []

        def fake_post(url, json=None, timeout=None):
            timeouts.append(timeout)
            return FakeResponse({"choices": [{"message": {"content": "{}"}}]})

        messages = teacher_messages("SYSTEM PREFIX", "USER TASK")

        default_client = LlamaServerClient("http://llama.example:11437", post=fake_post)
        self.assertIsNone(default_client.timeout)
        default_client.complete(messages)

        zero_client = LlamaServerClient("http://llama.example:11437", timeout=0, post=fake_post)
        self.assertIsNone(zero_client.timeout)
        zero_client.complete(messages)

        bounded_client = LlamaServerClient("http://llama.example:11437", timeout=600, post=fake_post)
        self.assertEqual(bounded_client.timeout, 600)
        bounded_client.complete(messages)

        self.assertEqual(timeouts, [(10, None), (10, None), (10, 600)])

    def test_restore_slot_posts_freeze_filename(self):
        captured = {}

        def fake_post(url, json=None, timeout=None):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse({"id_slot": 0, "filename": json["filename"]})

        client = LlamaServerClient(
            "http://llama.example:11437",
            model=DEFAULT_TEACHER_MODEL,
            slot_filename=DEFAULT_SLOT_FILENAME,
            post=fake_post,
        )
        restored = client.restore_slot()
        self.assertEqual(captured["url"], "http://llama.example:11437/slots/0?action=restore")
        self.assertEqual(captured["json"]["filename"], "qwen4-35b-a3b-corpus-slot0-nothink.bin")
        self.assertEqual(restored["filename"], DEFAULT_SLOT_FILENAME)

    def test_stage2_config_matches_freeze(self):
        config = json.loads(Path("docs/experiments/2026-12-24-teacher-generated/stage2/config.json").read_text())
        self.assertEqual(config["llama_server_url"], "http://127.0.0.1:11437")
        self.assertEqual(config["model"], "qwen4:35b-a3b")
        self.assertEqual(config["slot_filename"], "qwen4-35b-a3b-corpus-slot0-nothink.bin")
        self.assertEqual(config["think"], "off")
        self.assertEqual(config["id_slot"], 0)
        self.assertTrue(config["stream"])
        self.assertIsNone(config["timeout"])

    def test_sse_streaming_assembly_and_live_file_flush(self):
        sse_lines = [
            'data: {"choices": [{"delta": {"reasoning_content": "plan "}}]}',
            'data: {"choices": [{"delta": {"reasoning_content": "step"}}]}',
            "",
            'data: {"choices": [{"delta": {"content": "{\\"entity_class\\": \\"person\\", "}}]}',
            'data: {"choices": [{"delta": {"content": "\\"entities\\": []}"}}]}',
            'data: {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 7}}',
            "data: [DONE]",
        ]
        captured = {}
        sse_response = FakeSSEResponse(sse_lines)

        def fake_post(url, json=None, timeout=None, stream=False):
            captured["url"] = url
            captured["json"] = json
            captured["timeout"] = timeout
            captured["stream"] = stream
            return sse_response

        with tempfile.TemporaryDirectory() as tmp:
            live_path = Path(tmp) / "live-stream.txt"
            seen_live_snapshots = []

            def on_chunk(kind, chunk):
                seen_live_snapshots.append((kind, chunk, live_path.read_text(encoding="utf-8")))

            client = LlamaServerClient(
                "http://llama.example:11437",
                model=DEFAULT_TEACHER_MODEL,
                post=fake_post,
            )
            result = client.complete(
                teacher_messages("SYSTEM PREFIX", "USER TASK"),
                live_path=live_path,
                on_chunk=on_chunk,
            )
            self.assertTrue(captured["stream"])
            self.assertTrue(captured["json"]["stream"])
            self.assertTrue(sse_response.closed)
            self.assertEqual(
                result["choices"][0]["message"]["content"],
                '{"entity_class": "person", "entities": []}',
            )
            self.assertEqual(result["choices"][0]["message"]["reasoning_content"], "plan step")
            self.assertEqual(result["usage"], {"prompt_tokens": 12, "completion_tokens": 7})
            # Verify each chunk was flushed to disk immediately as it arrived.
            self.assertEqual(len(seen_live_snapshots), 4)
            self.assertEqual(seen_live_snapshots[0], ("reasoning_content", "plan ", "plan "))
            self.assertEqual(seen_live_snapshots[1], ("reasoning_content", "step", "plan step"))
            self.assertIn('{"entity_class": "person", ', seen_live_snapshots[2][2])
            self.assertIn('{"entity_class": "person", "entities": []}', live_path.read_text(encoding="utf-8"))

    def test_parse_sse_stream_decodes_utf8_bytes_without_latin1_mojibake(self):
        utf8_text = "café — naïve — résumé — München"
        payload_chunk = json.dumps(
            {"choices": [{"delta": {"content": utf8_text}}]},
            ensure_ascii=False,
        )
        raw_sse_lines = [
            f"data: {payload_chunk}".encode("utf-8"),
            b"data: [DONE]",
        ]

        class RequestsLikeSSEResponse:
            """Simulates requests.Response on text/event-stream without charset."""

            def __init__(self, lines):
                self._lines = list(lines)
                self.headers = {"Content-Type": "text/event-stream"}
                self.decode_unicode_calls = []
                self.closed = False

            def iter_lines(self, decode_unicode=False):
                self.decode_unicode_calls.append(decode_unicode)
                for raw in self._lines:
                    # RFC 2616: requests defaults text/* without charset to ISO-8859-1.
                    yield raw.decode("iso-8859-1") if decode_unicode else raw

            def close(self):
                self.closed = True

        response = RequestsLikeSSEResponse(raw_sse_lines)
        with tempfile.TemporaryDirectory() as tmp:
            live_path = Path(tmp) / "live-utf8.txt"
            parsed = _parse_sse_stream(response, live_path=live_path)
            self.assertEqual(response.decode_unicode_calls, [False])
            self.assertTrue(response.closed)
            self.assertEqual(parsed["choices"][0]["message"]["content"], utf8_text)
            self.assertEqual(live_path.read_text(encoding="utf-8").strip(), utf8_text)

        class StrOnlySSEResponse:
            def iter_lines(self):
                yield f"data: {payload_chunk}"
                yield "data: [DONE]"

        str_parsed = _parse_sse_stream(StrOnlySSEResponse())
        self.assertEqual(str_parsed["choices"][0]["message"]["content"], utf8_text)

    def test_run_ledger_call_streams_live_and_preserves_raw_reply_on_invalid_json(self):
        attempt_streams = [
            FakeSSEResponse([
                'data: {"choices": [{"delta": {"content": "{\\"entity_class\\": \\"person\\", BROKEN"}}]}',
                "data: [DONE]",
            ]),
            FakeSSEResponse([
                'data: {"choices": [{"delta": {"content": "{\\"entity_class\\": \\"person\\", "}}]}',
                'data: {"choices": [{"delta": {"content": "\\"entities\\": []}"}}]}',
                "data: [DONE]",
            ]),
        ]

        def fake_post(url, json=None, timeout=None, stream=False):
            self.assertTrue(stream)
            return attempt_streams.pop(0)

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "pass1.jsonl"
            client = LlamaServerClient("http://llama.example:11437", post=fake_post)
            row = run_ledger_call(
                ledger_path=ledger,
                target_key=pass1_target_key("person"),
                system_prompt="SYSTEM PREFIX",
                user_prompt=pass1_user_prompt("person"),
                client=client,
                validator=lambda payload: validate_pass1_payload(payload, "person"),
            )
            self.assertEqual(row["status"], "success")
            self.assertEqual(row["attempt"], 2)

            live_text = (Path(tmp) / "live-stream.txt").read_text(encoding="utf-8")
            self.assertIn("=== pass1:person attempt 1 ===\n", live_text)
            self.assertIn("=== pass1:person attempt 2 ===\n", live_text)
            self.assertIn('{"entity_class": "person", BROKEN', live_text)
            self.assertIn('{"entity_class": "person", "entities": []}', live_text)

            safe_key = safe_target_filename(pass1_target_key("person"))
            raw_attempt1 = Path(tmp) / "raw" / f"{safe_key}-attempt1.txt"
            raw_attempt2 = Path(tmp) / "raw" / f"{safe_key}-attempt2.txt"
            self.assertTrue(raw_attempt1.is_file())
            self.assertTrue(raw_attempt2.is_file())
            self.assertEqual(raw_attempt1.read_text(encoding="utf-8"), '{"entity_class": "person", BROKEN')
            self.assertEqual(raw_attempt2.read_text(encoding="utf-8"), '{"entity_class": "person", "entities": []}')

    def test_no_stream_fallback_and_stage2_cli_flag_wiring(self):
        captured = {}

        def fake_post(url, json=None, timeout=None, stream=False):
            captured["json"] = json
            captured["stream"] = stream
            return FakeResponse({"choices": [{"message": {"content": '{"entity_class": "person", "entities": []}'}}]})

        client = LlamaServerClient("http://llama.example:11437", stream=False, post=fake_post)
        response = client.complete(teacher_messages("SYSTEM PREFIX", "USER TASK"))
        self.assertFalse(captured["stream"])
        self.assertFalse(captured["json"]["stream"])
        self.assertEqual(
            response["choices"][0]["message"]["content"],
            '{"entity_class": "person", "entities": []}',
        )

        run_extract_path = Path("docs/experiments/2026-12-24-teacher-generated/stage2/run_extract.py")
        spec = importlib.util.spec_from_file_location("stage2_run_extract", run_extract_path)
        run_extract = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run_extract)

        seen_client_kwargs = []

        class RecordingClient:
            def __init__(self, *args, stream=True, think=None, slot_filename=None, **kwargs):
                seen_client_kwargs.append({
                    "stream": stream,
                    "think": think,
                    "slot_filename": slot_filename,
                })

        def fake_run_pass1(*, corpus_dir, ledger_path, client, system_instruction=None, **_kwargs):
            return {"system_prompt_sha256": "abc", "corpus": {}, "classes": [], "roster": []}

        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            ledger_dir = Path(tmp) / "out"
            with patch("app.entity_cards.teacher_extract.LlamaServerClient", RecordingClient), patch(
                "app.entity_cards.teacher_extract.run_pass1", fake_run_pass1
            ), redirect_stdout(io.StringIO()):
                run_extract.main([
                    "--corpus-dir", str(corpus),
                    "--ledger-dir", str(ledger_dir),
                    "--pass", "1",
                    "--confirm-inference",
                ])
                run_extract.main([
                    "--corpus-dir", str(corpus),
                    "--ledger-dir", str(ledger_dir),
                    "--pass", "1",
                    "--no-stream",
                    "--confirm-inference",
                ])
        self.assertEqual(
            seen_client_kwargs,
            [
                {"stream": True, "think": "off", "slot_filename": "qwen4-35b-a3b-corpus-slot0-nothink.bin"},
                {"stream": False, "think": "off", "slot_filename": "qwen4-35b-a3b-corpus-slot0-nothink.bin"},
            ],
        )

    def test_pass1_roster_preview_artifact_builds_and_projects_for_visualizer(self):
        roster = [
            {
                "canonical_name": "Elena Vance",
                "entity_class": "person",
                "aliases": ["Vance", "The Archivist"],
                "disambiguation": "Chief records keeper in Volume One",
                "documents": ["Volume One", "Volume Two"],
            },
            {
                "canonical_name": "North Harbor",
                "entity_class": "place",
                "aliases": ["Old Pier"],
                "disambiguation": "",
                "documents": ["Volume One"],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            roster_json = root / "roster.json"
            roster_json.write_text(json.dumps({"roster": roster}), encoding="utf-8")
            pass1_jsonl = root / "pass1.jsonl"
            pass1_jsonl.write_text(
                "\n".join([
                    json.dumps({"target_key": "pass1:person", "status": "success", "payload": {"entity_class": "person", "entities": [roster[0]]}}),
                    json.dumps({"target_key": "pass1:place", "status": "success", "payload": {"entity_class": "place", "entities": [roster[1]]}}),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(len(load_pass1_roster(roster_json)), 2)
            self.assertEqual(len(load_pass1_roster(pass1_jsonl)), 2)

            built = build_roster_preview_artifact(
                roster=load_pass1_roster(pass1_jsonl),
                root=root,
                collection="synthetic_passages",
                corpus=corpus_id(),
                corpus_checksum="abc123",
            )
            artifact_id = built["manifest"]["artifact_id"]
            self.assertTrue(artifact_id.startswith("ec2_"))
            resolved = resolve_artifact(artifact_id, root=root, collection="synthetic_passages", corpus_checksum="abc123")
            loaded_manifest, loaded = load_artifact(artifact_id, root=root, collection="synthetic_passages", corpus_checksum="abc123")
            verify_sources(loaded, self.sources)
            projected = project(loaded_manifest, loaded)
            self.assertEqual(resolved["artifact_id"], artifact_id)
            self.assertEqual(len(projected["cards"]), 2)
            by_name = {card["name"]: card for card in projected["cards"]}
            self.assertEqual(by_name["Elena Vance"]["aliases"], ["The Archivist", "Vance"])
            payload = card_payload(projected, by_name["Elena Vance"]["key"])
            self.assertEqual(len(payload["name_records"]), 2)
            self.assertGreaterEqual(len(payload["claims"]), 4)

    def test_deduplicate_roster_drops_unknown_overlaps_and_self_aliases(self):
        roster = [
            {
                "canonical_name": "Elena Vance",
                "entity_class": "person",
                "aliases": ["Vance", "Elena Vance", "vance"],
                "documents": ["Volume One"],
            },
            {
                "canonical_name": "Harbor Guild",
                "entity_class": "organization",
                "aliases": ["The Guild", "Guild Press"],
                "documents": ["Volume One"],
            },
            {
                "canonical_name": "Harbor Guild",
                "entity_class": "publication",
                "aliases": ["Guild Press", "The Guild"],
                "documents": ["Volume Two"],
            },
            {
                "canonical_name": "the guild",
                "entity_class": "unknown",
                "aliases": ["The Guild"],
                "documents": ["Volume Two"],
            },
            {
                "canonical_name": "unnamed courier",
                "entity_class": "unknown",
                "aliases": ["unnamed courier"],
                "documents": ["Volume One"],
            },
        ]
        deduped = deduplicate_roster(roster)
        names = [(row["canonical_name"], row["entity_class"]) for row in deduped]
        self.assertEqual(
            names,
            [
                ("Elena Vance", "person"),
                ("Harbor Guild", "organization"),
                ("unnamed courier", "unknown"),
            ],
        )
        elena = deduped[0]
        self.assertEqual(elena["aliases"], ["Vance"])
        guild = deduped[1]
        self.assertEqual(guild["aliases"], ["The Guild", "Guild Press"])
        self.assertEqual(guild["documents"], ["Volume One", "Volume Two"])
        self.assertEqual(deduped[2]["aliases"], [])
        folded = json.dumps(deduped).casefold()
        for term in CORPUS_SPECIFIC_TERMS:
            self.assertNotIn(term, folded)

    def test_pass2_relaxes_quote_bounds_and_deduplicates_rows(self):
        payload = {
            "canonical_name": "Alex Rivera",
            "entity_class": "person",
            "aliases": [
                {"name": "Rivera", "context": "short name", "quote": "Call me Rivera"},
                {"name": "rivera", "context": "duplicate", "quote": "Call me Rivera"},
                {"name": "Alex Rivera", "context": "self", "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number."},
            ],
            "claims": [
                {
                    "topic": "Work",
                    "fact": "Logged the serial number.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Northwind Ledger",
                    "quote": "logged the serial number.",
                    "resolution_quote": "",
                },
                {
                    "topic": "Work",
                    "fact": "Logged the serial number.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Northwind Ledger",
                    "quote": "logged the serial number.",
                    "resolution_quote": "",
                },
            ],
            "relationships": [
                {
                    "target": "brass key",
                    "relation": "opened",
                    "qualification": "",
                    "document": "Northwind Ledger",
                    "quote": "opened the brass key cabinet",
                },
                {
                    "target": "brass key",
                    "relation": "opened",
                    "qualification": "again",
                    "document": "Northwind Ledger",
                    "quote": "opened the brass key cabinet",
                },
            ],
        }
        cleaned = validate_pass2_payload(payload, "Alex Rivera", "person")
        self.assertEqual([row["name"] for row in cleaned["aliases"]], ["Rivera"])
        self.assertEqual(len(cleaned["claims"]), 1)
        self.assertEqual(len(cleaned["relationships"]), 1)
        too_short = json.loads(json.dumps(payload))
        too_short["claims"][0]["quote"] = "too short"
        too_short["claims"][1]["quote"] = "also short"
        cleaned_short = validate_pass2_payload(too_short, "Alex Rivera", "person")
        self.assertEqual(cleaned_short["claims"], [])
        self.assertEqual(len(cleaned_short["relationships"]), 1)

    def test_llama_server_payload_and_client_send_max_tokens_and_repeat_penalty(self):
        messages = teacher_messages("SYSTEM PREFIX", "USER TASK")
        payload = llama_server_payload(
            messages,
            model=DEFAULT_TEACHER_MODEL,
            temperature=0,
            id_slot=0,
            max_tokens=8192,
            repeat_penalty=1.05,
        )
        self.assertEqual(payload["max_tokens"], 8192)
        self.assertEqual(payload["repeat_penalty"], 1.05)
        self.assertTrue(payload["cache_prompt"])
        self.assertEqual(payload["id_slot"], 0)
        self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})
        self.assertNotIn("think", payload)

        captured = {}

        def fake_post(url, json=None, timeout=None):
            captured["json"] = json
            return FakeResponse({"choices": [{"message": {"content": "{}"}}]})

        client = LlamaServerClient(
            "http://llama.example:11437",
            post=fake_post,
            max_tokens=8192,
            repeat_penalty=1.05,
        )
        client.complete(messages)
        self.assertEqual(captured["json"]["max_tokens"], 8192)
        self.assertEqual(captured["json"]["repeat_penalty"], 1.05)

        config = json.loads(Path("docs/experiments/2026-12-24-teacher-generated/stage2/config.json").read_text())
        self.assertEqual(config["max_tokens"], 8192)
        self.assertEqual(config["repeat_penalty"], 1.05)

    def test_sse_repetition_loop_circuit_breaker(self):
        repeated = '{"topic": "Identity", "fact": "The clerk repeated the same archive warning line.", "quote": "same"}'
        self.assertGreaterEqual(len(" ".join(repeated.split())), 40)
        lines = []
        for _ in range(4):
            chunk = json.dumps({"choices": [{"delta": {"content": repeated + "\n"}}]})
            lines.append(f"data: {chunk}")
        lines.append("data: [DONE]")
        response = FakeSSEResponse(lines)
        with self.assertRaises(IncompleteWindow) as raised:
            _parse_sse_stream(response)
        self.assertIn("repetition loop detected in SSE stream", str(raised.exception))
        self.assertTrue(response.closed)

        schema_lines = []
        for index in range(6):
            block = (
                "{\n"
                f'  "fact": "Harbor clerk recorded unique ledger event {index} after the night count.",\n'
                '  "document": "Northwind Harbor Night Ledger Notes",\n'
                f'  "quote": "unique harbor ledger quote number {index} after closing."\n'
                "}\n"
            )
            chunk = json.dumps({"choices": [{"delta": {"content": block}}]})
            schema_lines.append(f"data: {chunk}")
        schema_lines.append("data: [DONE]")
        parsed = _parse_sse_stream(FakeSSEResponse(schema_lines))
        self.assertIn("unique harbor ledger quote number 5", parsed["choices"][0]["message"]["content"])

    def test_quote_grounding_whitespace_and_casefold_exact_slices(self):
        sources = source_inventory([
            {
                "id": "p-space-1",
                "text": "Mira Chen stored the brass key\nin the archive drawer after the inventory count.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 2,
                "paragraph_end": 2,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-case-1",
                "text": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 3,
                "paragraph_end": 3,
                "part": 1,
                "part_end": 1,
            },
        ])
        spaced = ground_quote(
            "Mira Chen stored the brass key in the archive drawer after the inventory count.",
            sources,
            "Harbor Notes",
        )
        self.assertEqual(spaced["status"], "matched")
        self.assertEqual(spaced["span"]["normalization"], "whitespace")
        self.assertEqual(spaced["span"]["extraction_quote"], "Mira Chen stored the brass key in the archive drawer after the inventory count.")
        self.assertEqual(
            sources["p-space-1"]["text"][spaced["span"]["start"]:spaced["span"]["end"]],
            spaced["span"]["quote"],
        )
        self.assertIn("\n", spaced["span"]["quote"])

        folded = ground_quote(
            "harbor city closed the east pier during the winter storm and posted a public notice.",
            sources,
            "Harbor Notes",
        )
        self.assertEqual(folded["status"], "matched")
        self.assertEqual(folded["span"]["normalization"], "casefold")
        self.assertEqual(
            folded["span"]["extraction_quote"],
            "harbor city closed the east pier during the winter storm and posted a public notice.",
        )
        self.assertEqual(
            sources["p-case-1"]["text"][folded["span"]["start"]:folded["span"]["end"]],
            folded["span"]["quote"],
        )
        self.assertTrue(folded["span"]["quote"].startswith("Harbor City"))

    def test_quote_grounding_dropcap_spaces_keep_original_passage_slice(self):
        sources = source_inventory([
            {
                "id": "p-dropcap-1",
                "text": "CHAPTER 4\nT rue to the harbor master's warning, the east pier stayed closed.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 4,
                "paragraph_end": 4,
                "part": 1,
                "part_end": 1,
                "document_text": (
                    "True to the harbor master's warning, the east pier stayed closed. "
                    "An unexpected tide covered the lower steps before dawn. "
                    "A note arrived after the tide. "
                    "I puzzled over the brass key until the clerk returned with the ledger."
                ),
            },
            {
                "id": "p-dropcap-2",
                "text": "CHAPTER 5\nA n unexpected tide covered the lower steps before dawn.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 5,
                "paragraph_end": 5,
                "part": 1,
                "part_end": 1,
                "document_text": (
                    "True to the harbor master's warning, the east pier stayed closed. "
                    "An unexpected tide covered the lower steps before dawn. "
                    "A note arrived after the tide. "
                    "I puzzled over the brass key until the clerk returned with the ledger."
                ),
            },
            {
                "id": "p-plain-1",
                "text": "I puzzled over the brass key until the clerk returned with the ledger.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 6,
                "paragraph_end": 6,
                "part": 1,
                "part_end": 1,
                "document_text": (
                    "True to the harbor master's warning, the east pier stayed closed. "
                    "An unexpected tide covered the lower steps before dawn. "
                    "A note arrived after the tide. "
                    "I puzzled over the brass key until the clerk returned with the ledger."
                ),
            },
        ])
        dropped = ground_quote(
            "True to the harbor master's warning, the east pier stayed closed.",
            sources,
            "Harbor Notes",
        )
        self.assertEqual(dropped["status"], "matched")
        self.assertEqual(dropped["span"]["normalization"], "dropcap")
        self.assertEqual(
            dropped["span"]["quote"],
            "T rue to the harbor master's warning, the east pier stayed closed.",
        )
        self.assertEqual(
            sources["p-dropcap-1"]["text"][dropped["span"]["start"]:dropped["span"]["end"]],
            dropped["span"]["quote"],
        )

        article = ground_quote(
            "An unexpected tide covered the lower steps before dawn.",
            sources,
            "Harbor Notes",
        )
        self.assertEqual(article["status"], "matched")
        self.assertEqual(article["span"]["normalization"], "dropcap")
        self.assertEqual(
            article["span"]["quote"],
            "A n unexpected tide covered the lower steps before dawn.",
        )

        plain = ground_quote(
            "I puzzled over the brass key until the clerk returned with the ledger.",
            sources,
            "Harbor Notes",
        )
        self.assertEqual(plain["status"], "matched")
        self.assertNotEqual(plain["span"].get("normalization"), "dropcap")
        self.assertEqual(
            plain["span"]["quote"],
            "I puzzled over the brass key until the clerk returned with the ledger.",
        )

        joined_plain = ground_quote(
            "Ipuzzled over the brass key until the clerk returned with the ledger.",
            sources,
            "Harbor Notes",
        )
        self.assertEqual(joined_plain["status"], "mismatched")

    def test_pass2_article_unknown_tolerance_and_out_of_bounds_quote_skip(self):
        payload = {
            "canonical_name": "Northwind series",
            "entity_class": "publication",
            "aliases": [
                {"name": "the series", "context": "short name", "quote": "the series appeared in every catalog"},
            ],
            "claims": [
                {
                    "topic": "Identity",
                    "fact": "A named series.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Harbor Notes",
                    "quote": "the series appeared in every catalog listing.",
                    "resolution_quote": "",
                },
                {
                    "topic": "Other",
                    "fact": "Dropped short quote.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Harbor Notes",
                    "quote": "too short",
                    "resolution_quote": "",
                },
            ],
            "relationships": [
                {
                    "target": "Harbor Guild",
                    "relation": "published_by",
                    "qualification": "",
                    "document": "Harbor Notes",
                    "quote": "Hi.",
                },
                {
                    "target": "Harbor Guild",
                    "relation": "listed_by",
                    "qualification": "",
                    "document": "Harbor Notes",
                    "quote": "listed beside the series in the catalog.",
                },
            ],
        }
        cleaned = validate_pass2_payload(payload, "the Northwind series", "unknown")
        self.assertEqual(cleaned["canonical_name"], "the Northwind series")
        self.assertEqual(cleaned["entity_class"], "unknown")
        self.assertEqual(len(cleaned["claims"]), 1)
        self.assertEqual(len(cleaned["relationships"]), 1)
        self.assertEqual(cleaned["relationships"][0]["relation"], "listed_by")

        spaced = json.loads(json.dumps(payload))
        spaced["canonical_name"] = "  The   Northwind series "
        spaced["entity_class"] = "unknown"
        pinned = validate_pass2_payload(spaced, "the Northwind series", "unknown")
        self.assertEqual(pinned["canonical_name"], "the Northwind series")

        typed = json.loads(json.dumps(payload))
        typed["canonical_name"] = "Alex Rivera"
        typed["entity_class"] = "organization"
        with self.assertRaises(IncompleteWindow):
            validate_pass2_payload(typed, "Alex Rivera", "person")

        empty_after_drop = {
            "canonical_name": "Alex Rivera",
            "entity_class": "person",
            "aliases": [],
            "claims": [{
                "topic": "Work",
                "fact": "Logged the serial number.",
                "epistemic_status": "verified_fact",
                "held_by": "",
                "resolution": "",
                "document": "Northwind Ledger",
                "quote": "too short",
                "resolution_quote": "",
            }],
            "relationships": [],
        }
        with self.assertRaises(IncompleteWindow):
            validate_pass2_payload(empty_after_drop, "Alex Rivera", "person")

        folded = json.dumps(cleaned).casefold()
        for term in CORPUS_SPECIFIC_TERMS:
            self.assertNotIn(term, folded)

    def test_pass2_accepts_roster_alias_or_parenthetical_base_and_drops_empty_quotes(self):
        payload = {
            "canonical_name": "Harbor Bureau",
            "entity_class": "organization",
            "aliases": [
                {"name": "the Bureau", "context": "short name", "quote": "the Bureau opened at dawn"},
                {"name": "HB", "context": "initials", "quote": ""},
            ],
            "claims": [
                {
                    "topic": "Identity",
                    "fact": "A named bureau.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Harbor Notes",
                    "quote": "the Harbor Bureau kept the night ledger.",
                    "resolution_quote": "",
                },
                {
                    "topic": "Other",
                    "fact": "Dropped empty quote.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Harbor Notes",
                    "quote": "",
                    "resolution_quote": "",
                },
            ],
            "relationships": [
                {
                    "target": "Harbor Guild",
                    "relation": "audited_by",
                    "qualification": "",
                    "document": "Harbor Notes",
                    "quote": "",
                },
                {
                    "target": "Harbor Guild",
                    "relation": "listed_by",
                    "qualification": "",
                    "document": "Harbor Notes",
                    "quote": "listed beside the bureau in the catalog.",
                },
            ],
        }
        cleaned = validate_pass2_payload(
            payload,
            "Harbor Bureau (Coastal Office)",
            "organization",
            ["Harbor Bureau", "the Bureau"],
        )
        self.assertEqual(cleaned["canonical_name"], "Harbor Bureau (Coastal Office)")
        self.assertEqual([row["name"] for row in cleaned["aliases"]], ["the Bureau"])
        self.assertEqual(len(cleaned["claims"]), 1)
        self.assertEqual(len(cleaned["relationships"]), 1)
        self.assertEqual(cleaned["relationships"][0]["relation"], "listed_by")

        aliased = json.loads(json.dumps(payload))
        aliased["canonical_name"] = "the Bureau"
        pinned = validate_pass2_payload(
            aliased,
            "Harbor Bureau (Coastal Office)",
            "organization",
            ["Harbor Bureau", "the Bureau"],
        )
        self.assertEqual(pinned["canonical_name"], "Harbor Bureau (Coastal Office)")

        class_tagged = json.loads(json.dumps(payload))
        class_tagged["canonical_name"] = "Harbor Bureau (organization)"
        tagged = validate_pass2_payload(
            class_tagged,
            "Harbor Bureau",
            "organization",
            ["the Bureau"],
        )
        self.assertEqual(tagged["canonical_name"], "Harbor Bureau")
        self.assertEqual(tagged["entity_class"], "organization")

        mismatched = json.loads(json.dumps(payload))
        mismatched["canonical_name"] = "Northwind Guild"
        with self.assertRaises(IncompleteWindow):
            validate_pass2_payload(
                mismatched,
                "Harbor Bureau (Coastal Office)",
                "organization",
                ["Harbor Bureau", "the Bureau"],
            )

        folded = json.dumps(cleaned).casefold()
        for term in CORPUS_SPECIFIC_TERMS:
            self.assertNotIn(term, folded)

    def test_pass2_retry_keeps_prompt_hash_and_adds_roster_disambiguation(self):
        prompt = pass2_user_prompt("Harbor Notes", "publication", ["Harbor Bureau"])
        self.assertNotIn("blue-cover exposé", prompt)
        retry = retry_user_prompt(
            "pass 2 entity_class mismatch",
            canonical_name="Harbor Notes",
            entity_class="publication",
            disambiguation="A blue-cover exposé about the bureau, distinct from the bureau itself.",
        )
        self.assertIn("Harbor Notes (publication)", retry)
        self.assertIn("Do not switch to a colliding entity of another class.", retry)
        self.assertIn("blue-cover exposé", retry)
        messages = teacher_messages(
            "SYSTEM PREFIX",
            prompt,
            "pass 2 entity_class mismatch",
            retry_context={
                "canonical_name": "Harbor Notes",
                "entity_class": "publication",
                "disambiguation": "A blue-cover exposé about the bureau, distinct from the bureau itself.",
            },
        )
        self.assertEqual(messages[1]["content"], prompt)
        self.assertEqual(messages[2]["content"], retry)

        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "notes.txt").write_text("A clerk opened the archive before dawn.", encoding="utf-8")
            ledger = Path(tmp) / "pass2.jsonl"
            roster = [{
                "canonical_name": "Harbor Notes",
                "entity_class": "publication",
                "aliases": ["Harbor Bureau"],
                "disambiguation": "A blue-cover exposé about the bureau, distinct from the bureau itself.",
            }]
            wrong = {
                "canonical_name": "Harbor Notes",
                "entity_class": "organization",
                "aliases": [],
                "claims": [{
                    "topic": "Identity",
                    "fact": "A named bureau.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Harbor Notes",
                    "quote": "the Harbor Bureau kept the night ledger.",
                    "resolution_quote": "",
                }],
                "relationships": [],
            }
            right = {
                "canonical_name": "Harbor Notes",
                "entity_class": "publication",
                "aliases": [],
                "claims": [{
                    "topic": "Identity",
                    "fact": "A published exposé.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Harbor Notes",
                    "quote": "the Harbor Bureau kept the night ledger.",
                    "resolution_quote": "",
                }],
                "relationships": [],
            }
            client = FakeClient([json.dumps(wrong), json.dumps(right)])
            result = run_pass2(
                corpus_dir=corpus,
                ledger_path=ledger,
                client=client,
                roster=roster,
                max_attempts=2,
            )
            self.assertEqual(len(client.calls), 2)
            self.assertEqual(client.calls[0][1]["content"], prompt)
            self.assertEqual(len(client.calls[0]), 2)
            self.assertEqual(len(client.calls[1]), 3)
            self.assertIn("publication", client.calls[1][2]["content"])
            self.assertIn("blue-cover exposé", client.calls[1][2]["content"])
            self.assertEqual(result["cards"][0]["payload"]["entity_class"], "publication")
            digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            self.assertEqual(result["cards"][0]["prompt_sha256"], digest)

        folded = retry.casefold()
        for term in CORPUS_SPECIFIC_TERMS:
            self.assertNotIn(term, folded)

    def test_quote_grounding_typographic_punctuation_and_bounded_multihit(self):
        sources = source_inventory([
            {
                "id": "p-typo-1",
                "text": "The clerk said, \u201cCall me Rivera,\u201d\nafter the night shift ended at the harbor office.",
                "book": "Northwind Ledger",
                "book_file": "northwind-ledger.txt",
                "section": "s1",
                "paragraph": 2,
                "paragraph_end": 2,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-punct-1",
                "text": "Mira Chen stored the brass key. Then she closed the archive drawer.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 2,
                "paragraph_end": 2,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-hit-a",
                "text": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 3,
                "paragraph_end": 3,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-hit-b",
                "text": "Harbor City closed the east pier during the winter storm and posted a public notice.",
                "book": "Northwind Ledger",
                "book_file": "northwind-ledger.txt",
                "section": "s1",
                "paragraph": 5,
                "paragraph_end": 5,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-short-a",
                "text": "Welcome back. The clerk waited.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 6,
                "paragraph_end": 6,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-short-b",
                "text": "Welcome back. The clerk waited.",
                "book": "Northwind Ledger",
                "book_file": "northwind-ledger.txt",
                "section": "s1",
                "paragraph": 6,
                "paragraph_end": 6,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-many-1",
                "text": "The same public warning appeared in the harbor log once more today.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 7,
                "paragraph_end": 7,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-many-2",
                "text": "The same public warning appeared in the harbor log once more today.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 8,
                "paragraph_end": 8,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-many-3",
                "text": "The same public warning appeared in the harbor log once more today.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 9,
                "paragraph_end": 9,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-many-4",
                "text": "The same public warning appeared in the harbor log once more today.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 10,
                "paragraph_end": 10,
                "part": 1,
                "part_end": 1,
            },
        ])
        folded = ground_quote(
            'The clerk said, "Call me Rivera," after the night shift ended at the harbor office.',
            sources,
            "Northwind Ledger",
        )
        self.assertEqual(folded["status"], "matched")
        self.assertEqual(folded["span"]["normalization"], "whitespace")
        self.assertEqual(
            sources["p-typo-1"]["text"][folded["span"]["start"]:folded["span"]["end"]],
            folded["span"]["quote"],
        )
        self.assertIn("\u201c", folded["span"]["quote"])
        self.assertIn("\n", folded["span"]["quote"])

        punctuated = ground_quote(
            "Mira Chen stored the brass key, Then she closed the archive drawer.",
            sources,
            "Harbor Notes",
        )
        self.assertEqual(punctuated["status"], "matched")
        self.assertEqual(punctuated["span"]["normalization"], "punctuation")
        self.assertEqual(
            punctuated["span"]["extraction_quote"],
            "Mira Chen stored the brass key, Then she closed the archive drawer.",
        )
        self.assertEqual(
            sources["p-punct-1"]["text"][punctuated["span"]["start"]:punctuated["span"]["end"]],
            punctuated["span"]["quote"],
        )

        two_hit = ground_quote(
            "Harbor City closed the east pier during the winter storm and posted a public notice.",
            sources,
        )
        self.assertEqual(two_hit["status"], "matched")
        self.assertEqual(two_hit["span"]["passage_id"], "p-hit-a")
        self.assertEqual(two_hit["candidate_count"], 2)
        self.assertEqual(
            sources["p-hit-a"]["text"][two_hit["span"]["start"]:two_hit["span"]["end"]],
            two_hit["span"]["quote"],
        )

        short_multi = ground_quote("Welcome back.", sources)
        self.assertEqual(short_multi["status"], "ambiguous")

        many = ground_quote(
            "The same public warning appeared in the harbor log once more today.",
            sources,
        )
        self.assertEqual(many["status"], "ambiguous")
        self.assertEqual(len(many["candidates"]), 4)

    def test_relationship_target_resolution_and_unknown_dedup(self):
        passages = [
            {
                "id": "p-rel-1",
                "text": "Elena Vance briefed the Harbor Guild before dawn.",
                "book": "Northwind Ledger",
                "book_file": "northwind-ledger.txt",
                "section": "s1",
                "paragraph": 1,
                "paragraph_end": 1,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-rel-2",
                "text": "Mira Chen filed the night ledger with P. G. Hale after the inventory count.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 2,
                "paragraph_end": 2,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-rel-3",
                "text": "Inspector Rowan Hale closed the Night Desk at midnight.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 3,
                "paragraph_end": 3,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-rel-4",
                "text": "The clerk left a sealed envelope for the Night Desk courier.",
                "book": "Northwind Ledger",
                "book_file": "northwind-ledger.txt",
                "section": "s1",
                "paragraph": 4,
                "paragraph_end": 4,
                "part": 1,
                "part_end": 1,
            },
        ]
        sources = source_inventory(passages)
        roster = [
            {
                "canonical_name": "Harbor Guild",
                "entity_class": "organization",
                "aliases": ["the Guild", "HBG"],
            },
            {
                "canonical_name": "Elena Vance",
                "entity_class": "person",
                "aliases": ["Vance"],
            },
            {
                "canonical_name": "Mira Chen",
                "entity_class": "person",
                "aliases": [],
            },
        ]
        cards = [
            {
                "canonical_name": "Elena Vance",
                "entity_class": "person",
                "aliases": [],
                "claims": [{
                    "topic": "Work",
                    "fact": "Briefed the Harbor Guild before dawn.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Northwind Ledger",
                    "quote": "Elena Vance briefed the Harbor Guild before dawn.",
                    "resolution_quote": "",
                }],
                "relationships": [
                    {
                        "target": "the Guild",
                        "relation": "briefed",
                        "qualification": "",
                        "document": "Northwind Ledger",
                        "quote": "Elena Vance briefed the Harbor Guild before dawn.",
                    },
                    {
                        "target": "Harbor Guild (HBG)",
                        "relation": "briefed",
                        "qualification": "",
                        "document": "Northwind Ledger",
                        "quote": "Elena Vance briefed the Harbor Guild before dawn.",
                    },
                ],
            },
            {
                "canonical_name": "Mira Chen",
                "entity_class": "person",
                "aliases": [],
                "claims": [{
                    "topic": "Work",
                    "fact": "Filed the night ledger with P. G. Hale.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Harbor Notes",
                    "quote": "Mira Chen filed the night ledger with P. G. Hale after the inventory count.",
                    "resolution_quote": "",
                }],
                "relationships": [
                    {
                        "target": "P. G. Hale",
                        "relation": "filed_with",
                        "qualification": "",
                        "document": "Harbor Notes",
                        "quote": "Mira Chen filed the night ledger with P. G. Hale after the inventory count.",
                    },
                    {
                        "target": "Inspector Rowan Hale",
                        "relation": "notified",
                        "qualification": "",
                        "document": "Harbor Notes",
                        "quote": "Inspector Rowan Hale closed the Night Desk at midnight.",
                    },
                    {
                        "target": "the Night Desk",
                        "relation": "left_for",
                        "qualification": "",
                        "document": "Northwind Ledger",
                        "quote": "The clerk left a sealed envelope for the Night Desk courier.",
                    },
                ],
            },
            {
                "canonical_name": "Harbor Guild",
                "entity_class": "organization",
                "aliases": [{"name": "the Guild", "context": "short name", "quote": "Elena Vance briefed the Harbor Guild before dawn."}],
                "claims": [{
                    "topic": "People",
                    "fact": "Received a dawn briefing from Elena Vance.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Northwind Ledger",
                    "quote": "Elena Vance briefed the Harbor Guild before dawn.",
                    "resolution_quote": "",
                }],
                "relationships": [
                    {
                        "target": "P.G. Hale",
                        "relation": "consulted",
                        "qualification": "",
                        "document": "Harbor Notes",
                        "quote": "Mira Chen filed the night ledger with P. G. Hale after the inventory count.",
                    },
                    {
                        "target": "Rowan Hale",
                        "relation": "contacted",
                        "qualification": "",
                        "document": "Harbor Notes",
                        "quote": "Inspector Rowan Hale closed the Night Desk at midnight.",
                    },
                    {
                        "target": "Night Desk",
                        "relation": "used",
                        "qualification": "",
                        "document": "Northwind Ledger",
                        "quote": "The clerk left a sealed envelope for the Night Desk courier.",
                    },
                ],
            },
        ]
        self.assertEqual(normalize_entity_key("P. G. Hale"), normalize_entity_key("P.G. Hale"))
        self.assertEqual(normalize_entity_key("the Night Desk"), normalize_entity_key("Night Desk"))
        self.assertEqual(normalize_entity_key("Inspector Rowan Hale"), normalize_entity_key("Rowan Hale"))
        resolver = EntityResolver(cards, roster)
        self.assertEqual(resolver.resolve("the Guild"), ("Harbor Guild", "organization"))
        self.assertEqual(resolver.resolve("Harbor Guild (HBG)"), ("Harbor Guild", "organization"))
        self.assertEqual(resolver.resolve("HBG"), ("Harbor Guild", "organization"))
        grounding = ground_cards(cards, sources, workers=1)
        windows, _dropped = cards_to_windows(cards, grounding, roster)
        labels = [entity["label"] for window in windows for entity in window["entities"]]
        unknown_labels = {
            entity["label"]
            for window in windows
            for entity in window["entities"]
            if entity["class"] == "unknown"
        }
        unknown_ids = {
            entity["id"]
            for window in windows
            for entity in window["entities"]
            if entity["class"] == "unknown"
        }
        self.assertNotIn("the Guild", labels)
        self.assertNotIn("Harbor Guild (HBG)", labels)
        self.assertEqual(len([label for label in unknown_labels if normalize_entity_key(label) == "p.g. hale"]), 1)
        self.assertEqual(len([label for label in unknown_labels if normalize_entity_key(label) == "rowan hale"]), 1)
        self.assertEqual(len([label for label in unknown_labels if normalize_entity_key(label) == "night desk"]), 1)
        self.assertEqual(len(unknown_ids), len(unknown_labels))
        folded = json.dumps({"cards": cards, "roster": roster}).casefold()
        for term in CORPUS_SPECIFIC_TERMS:
            self.assertNotIn(term, folded)

        with tempfile.TemporaryDirectory() as tmp:
            built = build_teacher_artifact(
                cards=cards,
                sources=sources,
                root=Path(tmp),
                collection="fixture-teacher",
                corpus=corpus_id(),
                corpus_checksum="teacher-fixture-sha",
                roster=roster,
            )
            entities = built["data"]["entities"]
            names = [entity["label"] for entity in entities]
            self.assertEqual(len(names), len(set(name.casefold() for name in names)))
            unknown = [entity for entity in entities if entity["class"] == "unknown"]
            unknown_keys = [normalize_entity_key(entity["label"]) for entity in unknown]
            self.assertEqual(len(unknown_keys), len(set(unknown_keys)))
            claim_keys = []
            for claim in built["data"]["claims"]:
                value = claim["value"]
                if isinstance(value, str):
                    value = " ".join(value.casefold().split())
                claim_keys.append((
                    claim["subject"], claim["kind"], claim["predicate"], claim["object"],
                    claim["property"], value, claim["negated"],
                ))
            self.assertEqual(len(claim_keys), len(set(claim_keys)))

        ambiguous_roster = roster + [
            {"canonical_name": "Northwind Bureau", "entity_class": "organization", "aliases": ["Shared Desk"]},
            {"canonical_name": "Southwind Bureau", "entity_class": "organization", "aliases": ["Shared Desk"]},
        ]
        ambiguous = EntityResolver(cards, ambiguous_roster)
        self.assertIsNone(ambiguous.resolve("Shared Desk"))

    def test_multicore_grounding_matches_sequential(self):
        sequential = ground_cards(self.fixture["cards"], self.sources, workers=1)
        parallel = ground_cards(self.fixture["cards"], self.sources, workers=2)
        self.assertEqual(sequential["quote_match_rate"], parallel["quote_match_rate"])
        self.assertEqual(sequential["matched_quotes"], parallel["matched_quotes"])
        self.assertEqual(sequential["ambiguous_quotes"], parallel["ambiguous_quotes"])
        self.assertEqual(sequential["mismatched_quotes"], parallel["mismatched_quotes"])
        self.assertEqual(
            [(row["owner"], row["kind"], row["index"], row["status"], row.get("span")) for row in sequential["quotes"]],
            [(row["owner"], row["kind"], row["index"], row["status"], row.get("span")) for row in parallel["quotes"]],
        )

    def test_entity_attribution_catches_conflated_name_in_fact(self):
        """Reproduce: fact names entity X, but matched passage is about entity Y."""
        # Synthetic corpus: two entities with similar roles
        passages = [
            {
                "id": "p-conflate-1",
                "text": "Maria told Elena that her father was a criminal. My father molested me for a year. Elena looked away.",
                "book": "Volume One",
                "book_file": "volume-one.txt",
                "section": "s1",
                "paragraph": 1,
                "paragraph_end": 1,
                "part": 1,
                "part_end": 1,
            },
            {
                "id": "p-conflate-2",
                "text": "Alexander was born in 1940. He defected to the West in 1976. Alexander was a spy.",
                "book": "Volume Two",
                "book_file": "volume-two.txt",
                "section": "s1",
                "paragraph": 1,
                "paragraph_end": 1,
                "part": 1,
                "part_end": 1,
            },
        ]
        sources = source_inventory(passages)
        
        # Card for "Alexander" with a conflated claim
        # The fact mentions "Maria's father" but the quote is about Maria, not Alexander
        card = {
            "canonical_name": "Alexander",
            "entity_class": "person",
            "aliases": [],
            "claims": [
                {
                    "topic": "Relationships",
                    "fact": "Alexander was Maria's father who molested her for a year.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Volume One",
                    "quote": "My father molested me for a year.",
                    "resolution_quote": "",
                },
            ],
            "relationships": [],
        }
        
        grounding = ground_cards([card], sources, workers=1)
        
        # The quote should match (it exists in the corpus)
        claim_quote = None
        for q in grounding["quotes"]:
            if q["owner"] == "person:Alexander" and q["kind"] == "claim" and q["index"] == 0:
                claim_quote = q
                break
        
        self.assertIsNotNone(claim_quote)
        self.assertEqual(claim_quote["status"], "matched")
        
        # But the attribution check should catch the conflation
        # "Maria" appears in the passage, but "Alexander" does not
        attribution = claim_quote.get("attribution")
        self.assertIsNotNone(attribution)
        self.assertIn(attribution["status"], ("attribution_mismatch", "pronoun_orphan"))
        
        # Verify that cards_to_windows drops the conflated claim
        windows, dropped = cards_to_windows([card], grounding)
        dropped_reasons = [d.get("status") for d in dropped]
        self.assertIn("attribution_rejected", dropped_reasons)
        
        # The card should have no claims (all dropped due to attribution issues)
        total_claims = sum(len(w["claims"]) for w in windows)
        self.assertEqual(total_claims, 0)

    def test_entity_attribution_catches_pronoun_orphan_quote(self):
        """Reproduce: pronoun-only quote from another entity's dialogue."""
        passages = [
            {
                "id": "p-orphan-1",
                "text": "Martin said: 'I've never touched another man, except for my father. That was my duty.' Then he left.",
                "book": "Volume One",
                "book_file": "volume-one.txt",
                "section": "s1",
                "paragraph": 1,
                "paragraph_end": 1,
                "part": 1,
                "part_end": 1,
            },
        ]
        sources = source_inventory(passages)
        
        # Card for "Alexander" incorrectly using Martin's quote
        card = {
            "canonical_name": "Alexander",
            "entity_class": "person",
            "aliases": [],
            "claims": [
                {
                    "topic": "Events",
                    "fact": "Alexander initiated his son into violence when the son was fourteen.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Volume One",
                    "quote": "I've never touched another man, except for my father. That was my duty.",
                    "resolution_quote": "",
                },
            ],
            "relationships": [],
        }
        
        grounding = ground_cards([card], sources, workers=1)
        
        claim_quote = None
        for q in grounding["quotes"]:
            if q["owner"] == "person:Alexander" and q["kind"] == "claim" and q["index"] == 0:
                claim_quote = q
                break
        
        self.assertIsNotNone(claim_quote)
        self.assertEqual(claim_quote["status"], "matched")
        
        # The attribution check should flag this as a pronoun orphan
        # because "Alexander" doesn't appear in the passage and the quote is pronoun-heavy
        attribution = claim_quote.get("attribution")
        self.assertIsNotNone(attribution)
        self.assertIn(attribution["status"], ("attribution_mismatch", "pronoun_orphan"))

    def test_entity_attribution_verifies_correct_claim(self):
        """Verify: correctly anchored claim passes attribution check."""
        passages = [
            {
                "id": "p-correct-1",
                "text": "Alexander Rivera opened the brass key cabinet before dawn and logged the serial number.",
                "book": "Harbor Notes",
                "book_file": "harbor-notes.txt",
                "section": "s1",
                "paragraph": 1,
                "paragraph_end": 1,
                "part": 1,
                "part_end": 1,
            },
        ]
        sources = source_inventory(passages)
        
        card = {
            "canonical_name": "Alexander Rivera",
            "entity_class": "person",
            "aliases": [],
            "claims": [
                {
                    "topic": "Work",
                    "fact": "Alexander Rivera logged the serial number before dawn.",
                    "epistemic_status": "verified_fact",
                    "held_by": "",
                    "resolution": "",
                    "document": "Harbor Notes",
                    "quote": "Alexander Rivera opened the brass key cabinet before dawn and logged the serial number.",
                    "resolution_quote": "",
                },
            ],
            "relationships": [],
        }
        
        grounding = ground_cards([card], sources, workers=1)
        
        claim_quote = None
        for q in grounding["quotes"]:
            if q["owner"] == "person:Alexander Rivera" and q["kind"] == "claim" and q["index"] == 0:
                claim_quote = q
                break
        
        self.assertIsNotNone(claim_quote)
        self.assertEqual(claim_quote["status"], "matched")
        
        # Attribution should be verified (name appears in passage)
        attribution = claim_quote.get("attribution")
        if attribution:
            self.assertEqual(attribution["status"], "verified")
        
        # The claim should be accepted
        windows, dropped = cards_to_windows([card], grounding)
        self.assertEqual(len(windows), 1)
        self.assertEqual(len(windows[0]["claims"]), 1)

    def test_prompt_contains_entity_anchoring_rules(self):
        """Verify: Pass 2 prompt includes entity-anchoring rules."""
        prompt = pass2_user_prompt("Alex Rivera", "person", ["Rivera"])
        self.assertIn("ENTITY ANCHORING", prompt)
        self.assertIn("NO PRONOUN-ONLY ATTRIBUTION", prompt)
        self.assertIn("NO CROSS-ENTITY BLEED", prompt)
        self.assertIn("DOCUMENT MATCHING", prompt)
        
        # Verify corpus-agnostic (no corpus-specific terms)
        folded = prompt.casefold()
        for term in CORPUS_SPECIFIC_TERMS:
            self.assertNotIn(term, folded)

    def test_retry_prompt_includes_entity_anchoring(self):
        """Verify: retry prompt includes entity-anchoring instructions."""
        retry = retry_user_prompt(
            "validation error",
            canonical_name="Alex Rivera",
            entity_class="person",
        )
        self.assertIn("ENTITY", retry.upper())
        self.assertIn("pronoun", retry.lower())
        self.assertIn("appear in the supporting quote", retry)
        
        folded = retry.casefold()
        for term in CORPUS_SPECIFIC_TERMS:
            self.assertNotIn(term, folded)

    def test_registry_does_not_corrupt_words_with_rstrip(self):
        """Bug 1 regression: .rstrip("'s") must not corrupt words like 'Was'->'Wa'."""
        # The old code used .rstrip("'s") which corrupted words.
        # New code uses registry-based matching with full names + last names only.
        cards = [
            {
                "canonical_name": "Nils Hansen",
                "entity_class": "person",
                "aliases": [],
                "claims": [],
                "relationships": [],
            },
        ]
        registry = build_entity_registry(cards)
        # "Nils" (first name) should NOT be a registered variant (too ambiguous)
        nils_keys = [k for k in registry if k == "nils"]
        self.assertEqual(nils_keys, [], "First name 'Nils' should not be registered")
        # "Hansen" (last name) SHOULD be registered (distinctive, len >= 4)
        self.assertIn("hansen", registry)
        # Full name should be registered
        self.assertIn("nils hansen", registry)
        
        # Verify sentence-initial words in facts are not extracted as entities
        fact = "Was he physically small? He served in the army. In July he defected."
        asserted = _extract_asserted_entities(fact, registry)
        # None of the sentence-initial words (Was, He, In, July) should be extracted
        self.assertEqual(asserted, set())

    def test_registry_accepts_aliases(self):
        """Bug 2 regression: aliases should match (e.g., 'Mimmi' -> 'Miriam Wu')."""
        cards = [
            {
                "canonical_name": "Miriam Wu",
                "entity_class": "person",
                "aliases": [{"name": "Mimmi", "context": "nickname", "quote": "Call me Mimmi"}],
                "claims": [],
                "relationships": [],
            },
        ]
        registry = build_entity_registry(cards)
        # "Mimmi" should be a registered variant
        self.assertIn("mimmi", registry)
        # Looking up "Mimmi" in text should find Miriam Wu
        found = _registry_lookup("I've always liked having sex with you, Mimmi.", registry)
        self.assertIn(("Miriam Wu", "person"), found)
        # Looking up "Miriam Wu" should also work
        found2 = _registry_lookup("Miriam Wu felt tears running down her cheeks.", registry)
        self.assertIn(("Miriam Wu", "person"), found2)

    def test_neighborhood_includes_adjacent_passages(self):
        """Bug 3 regression: neighborhood should include ±2 passages in same document."""
        passages = [
            {"id": f"p-{i}", "text": f"Passage {i} mentions Alice.", "book": "Doc A",
             "book_file": "doc-a.txt", "section": "s1", "paragraph": i,
             "paragraph_end": i, "part": 1, "part_end": 1}
            for i in range(10)
        ]
        # Add passages from a different document
        passages.append({"id": "p-other", "text": "Other doc passage.", "book": "Doc B",
                         "book_file": "doc-b.txt", "section": "s1", "paragraph": 1,
                         "paragraph_end": 1, "part": 1, "part_end": 1})
        sources = source_inventory(passages)
        neighborhood = build_document_neighborhood(sources, neighbor_count=2)
        
        # Passage p-5 should have neighbors p-3, p-4, p-5, p-6, p-7
        neighbors = neighborhood.get("p-5", [])
        self.assertIn("p-3", neighbors)
        self.assertIn("p-4", neighbors)
        self.assertIn("p-5", neighbors)
        self.assertIn("p-6", neighbors)
        self.assertIn("p-7", neighbors)
        # Should NOT include passages from other documents
        self.assertNotIn("p-other", neighbors)
        self.assertEqual(len(neighbors), 5)
        
        # Edge case: p-0 should have neighbors p-0, p-1, p-2 (only forward)
        neighbors_0 = neighborhood.get("p-0", [])
        self.assertEqual(len(neighbors_0), 3)
        self.assertIn("p-0", neighbors_0)
        self.assertIn("p-1", neighbors_0)
        self.assertIn("p-2", neighbors_0)

    def test_document_entity_index(self):
        """Document-level entity index should track which entities appear in each document."""
        passages = [
            {"id": "p1", "text": "Alice Smith met Bob Jones at the cafe.", "book": "Doc A",
             "book_file": "a.txt", "section": "s1", "paragraph": 1,
             "paragraph_end": 1, "part": 1, "part_end": 1},
            {"id": "p2", "text": "Charlie Brown left the building.", "book": "Doc A",
             "book_file": "a.txt", "section": "s1", "paragraph": 2,
             "paragraph_end": 2, "part": 1, "part_end": 1},
            {"id": "p3", "text": "David Lee visited Eve Davis.", "book": "Doc B",
             "book_file": "b.txt", "section": "s1", "paragraph": 1,
             "paragraph_end": 1, "part": 1, "part_end": 1},
        ]
        sources = source_inventory(passages)
        cards = [
            {"canonical_name": "Alice Smith", "entity_class": "person", "aliases": [], "claims": [], "relationships": []},
            {"canonical_name": "Bob Jones", "entity_class": "person", "aliases": [], "claims": [], "relationships": []},
            {"canonical_name": "Charlie Brown", "entity_class": "person", "aliases": [], "claims": [], "relationships": []},
            {"canonical_name": "David Lee", "entity_class": "person", "aliases": [], "claims": [], "relationships": []},
            {"canonical_name": "Eve Davis", "entity_class": "person", "aliases": [], "claims": [], "relationships": []},
        ]
        registry = build_entity_registry(cards)
        doc_index = build_document_entity_index(sources, registry)
        
        # Doc A should contain Alice Smith, Bob Jones, Charlie Brown
        doc_a_entities = doc_index.get("Doc A", set())
        self.assertIn(("Alice Smith", "person"), doc_a_entities)
        self.assertIn(("Bob Jones", "person"), doc_a_entities)
        self.assertIn(("Charlie Brown", "person"), doc_a_entities)
        self.assertNotIn(("David Lee", "person"), doc_a_entities)
        
        # Doc B should contain David Lee and Eve Davis
        doc_b_entities = doc_index.get("Doc B", set())
        self.assertIn(("David Lee", "person"), doc_b_entities)
        self.assertIn(("Eve Davis", "person"), doc_b_entities)
        self.assertNotIn(("Alice Smith", "person"), doc_b_entities)

    def test_pronoun_orphan_only_applies_to_person_cards(self):
        """Pronoun orphan check should only reject person cards, not events/orgs."""
        passages = [
            {"id": "p1", "text": "They're not just planning to involve him in a scandal.",
             "book": "Doc A", "book_file": "a.txt", "section": "s1", "paragraph": 1,
             "paragraph_end": 1, "part": 1, "part_end": 1},
        ]
        sources = source_inventory(passages)
        
        # Event card with pronoun-only quote - should NOT be rejected
        event_card = {
            "canonical_name": "Some Event",
            "entity_class": "event",
            "aliases": [],
            "claims": [{
                "topic": "Events",
                "fact": "Something happened.",
                "epistemic_status": "verified_fact",
                "held_by": "",
                "resolution": "",
                "document": "Doc A",
                "quote": "They're not just planning to involve him in a scandal.",
                "resolution_quote": "",
            }],
            "relationships": [],
        }
        grounding = ground_cards([event_card], sources, workers=1)
        for q in grounding["quotes"]:
            if q["kind"] == "claim":
                attr = q.get("attribution")
                # Event cards should not be flagged as pronoun_orphan
                if attr:
                    self.assertNotEqual(attr["status"], "pronoun_orphan")

    def test_true_conflation_caught_relationship_target_absent_from_document(self):
        """Integration test: relationship target absent from document should be rejected."""
        passages = [
            {"id": "p1", "text": "Harriet said: My father molested me for a year. She was sixteen.",
             "book": "Book One", "book_file": "one.txt", "section": "s1", "paragraph": 1,
             "paragraph_end": 1, "part": 1, "part_end": 1},
            {"id": "p2", "text": "Zalachenko was born in 1940. He defected in 1976.",
             "book": "Book Two", "book_file": "two.txt", "section": "s1", "paragraph": 1,
             "paragraph_end": 1, "part": 1, "part_end": 1},
        ]
        sources = source_inventory(passages)
        
        cards = [
            {
                "canonical_name": "The Disappearance of Harriet",
                "entity_class": "event",
                "aliases": [],
                "claims": [],
                "relationships": [{
                    "target": "Alexander Zalachenko",
                    "relation": "father",
                    "qualification": "Harriet's father",
                    "document": "Book One",
                    "quote": "My father molested me for a year.",
                }],
            },
            {
                "canonical_name": "Alexander Zalachenko",
                "entity_class": "person",
                "aliases": [{"name": "Zala", "context": "nickname", "quote": "Call me Zala"}],
                "claims": [],
                "relationships": [],
            },
        ]
        grounding = ground_cards(cards, sources, workers=1)
        
        # Find the relationship quote
        rel_quote = None
        for q in grounding["quotes"]:
            if q["owner"] == "event:The Disappearance of Harriet" and q["kind"] == "relationship":
                rel_quote = q
                break
        
        self.assertIsNotNone(rel_quote)
        self.assertEqual(rel_quote["status"], "matched")
        
        # The attribution should catch that Zalachenko is not in Book One
        attr = rel_quote.get("attribution")
        self.assertIsNotNone(attr)
        self.assertEqual(attr["status"], "attribution_mismatch")
        missing = attr.get("missing_entities", [])
        self.assertTrue(any(e["canonical_name"] == "Alexander Zalachenko" for e in missing))

    def test_per_document_pass1_caps_and_prompts_are_corpus_agnostic(self):
        expected = {
            "person": 25,
            "organization": 10,
            "place": 10,
            "event": 10,
            "object": 6,
            "publication": 5,
            "unknown": 3,
        }
        self.assertEqual(PASS1_PER_DOCUMENT_CLASS_LIMITS, expected)
        self.assertEqual(PASS1_CLASS_LIMITS["person"], 40)
        for entity_class in CLASSES:
            prompt = pass1_user_prompt(entity_class, per_document=True, document_title="Harbor Notes")
            self.assertIn(f"Include at most {expected[entity_class]} entities", prompt)
            self.assertIn("Document title: Harbor Notes", prompt)
            self.assertIn("ONLY the single provided document", prompt)
            folded = prompt.casefold()
            for term in CORPUS_SPECIFIC_TERMS:
                self.assertNotIn(term, folded)
        overflow = {
            "entity_class": "unknown",
            "entities": [
                {
                    "canonical_name": f"Relic {index}",
                    "entity_class": "unknown",
                    "aliases": [],
                    "disambiguation": "",
                    "documents": ["Other Title"],
                }
                for index in range(5)
            ],
        }
        cleaned = validate_pass1_payload(
            overflow,
            "unknown",
            per_document=True,
            document_title="Harbor Notes",
            source_text="A clerk opened the archive before dawn.",
        )
        self.assertEqual(len(cleaned["entities"]), 3)
        self.assertTrue(all(row["documents"] == ["Harbor Notes"] for row in cleaned["entities"]))

    def test_per_document_pass2_quote_ceiling_typography_and_stray_script(self):
        prompt = pass2_user_prompt(
            "Alex Rivera",
            "person",
            ["Rivera"],
            per_document=True,
            document_title="Harbor Notes",
        )
        self.assertIn("exact 8-25 word verbatim quote", prompt)
        self.assertIn("3-80 words is allowed", prompt)
        self.assertIn(TYPOGRAPHY_GROUNDING_NOTE, prompt)
        self.assertIn("Document title: Harbor Notes", prompt)
        self.assertEqual(ENTITY_QUOTE_WORD_MAX, 80)
        self.assertEqual(QUOTE_WORD_MAX, 40)
        folded = (prompt + "\n" + PASS2_PER_DOCUMENT_USER_PROMPT).casefold()
        for term in CORPUS_SPECIFIC_TERMS:
            self.assertNotIn(term, folded)

        long_quote = " ".join(f"word{index}" for index in range(1, 51))
        too_long = " ".join(f"word{index}" for index in range(1, 82))
        source = f"Alex Rivera recorded that {long_quote} before dawn."
        payload = {
            "canonical_name": "Alex Rivera",
            "entity_class": "person",
            "aliases": [],
            "claims": [{
                "topic": "Work",
                "fact": "Recorded a long inventory sentence.",
                "epistemic_status": "verified_fact",
                "held_by": "",
                "resolution": "",
                "document": "Wrong Title",
                "quote": long_quote,
                "resolution_quote": "",
            }],
            "relationships": [],
        }
        accepted = validate_pass2_payload(
            payload,
            "Alex Rivera",
            "person",
            per_document=True,
            document_title="Harbor Notes",
            source_text=source,
        )
        self.assertEqual(accepted["claims"][0]["document"], "Harbor Notes")
        self.assertEqual(accepted["claims"][0]["quote"], long_quote)
        legacy_payload = json.loads(json.dumps(payload))
        legacy_payload["aliases"] = [{"name": "Rivera", "context": "short", "quote": "Call me Rivera"}]
        legacy = validate_pass2_payload(legacy_payload, "Alex Rivera", "person")
        self.assertEqual(legacy["claims"], [])
        payload["claims"][0]["quote"] = too_long
        rejected = validate_pass2_payload(
            {**payload, "aliases": [{"name": "Rivera", "context": "short", "quote": "Call me Rivera"}]},
            "Alex Rivera",
            "person",
            per_document=True,
            document_title="Harbor Notes",
            source_text=source + " Call me Rivera",
        )
        self.assertEqual(rejected["claims"], [])
        with self.assertRaises(IncompleteWindow):
            validate_pass2_payload(
                {
                    "canonical_name": "Alex Rivera",
                    "entity_class": "person",
                    "aliases": [{"name": "Rivera", "context": "short", "quote": "Call me Rivera 绑"}],
                    "claims": [],
                    "relationships": [],
                },
                "Alex Rivera",
                "person",
                per_document=True,
                document_title="Harbor Notes",
                source_text="Call me Rivera after the night shift.",
            )

    def test_per_document_extract_uses_single_document_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "notes.txt").write_text("Alex Rivera opened the archive before dawn.", encoding="utf-8")
            (corpus / "ledger.txt").write_text("Mira Chen stored the brass key after inventory.", encoding="utf-8")
            prefix, summary = single_document_system_prefix(corpus, "notes")
            self.assertEqual(summary["document_count"], 1)
            self.assertIn("=== DOCUMENT: notes ===", prefix)
            self.assertNotIn("Mira Chen stored the brass key", prefix)
            replies = [json.dumps({"entity_class": entity_class, "entities": []}) for entity_class in CLASSES]
            client = FakeClient(replies)
            result = run_pass1(
                corpus_dir=corpus,
                ledger_path=Path(tmp) / "pass1.jsonl",
                client=client,
                document_title="notes",
                per_document=True,
            )
            self.assertTrue(result["per_document"])
            self.assertEqual(result["document_title"], "notes")
            self.assertEqual(client.calls[0][0]["content"], prefix)
            self.assertIn("Include at most 25 entities", client.calls[0][1]["content"])

    def test_cross_document_card_merge_dedup_and_provenance(self):
        merged = merge_per_document_cards([
            {
                "document_title": "Harbor Notes",
                "roster": [{
                    "canonical_name": "Alex Rivera",
                    "entity_class": "person",
                    "aliases": ["Rivera"],
                    "disambiguation": "archive clerk",
                    "documents": ["Harbor Notes"],
                }, {
                    "canonical_name": "Harbor Bureau",
                    "entity_class": "organization",
                    "aliases": ["the Bureau"],
                    "disambiguation": "",
                    "documents": ["Harbor Notes"],
                }],
                "cards": [{
                    "canonical_name": "Alex Rivera",
                    "entity_class": "person",
                    "aliases": [{
                        "name": "Rivera",
                        "context": "short name",
                        "quote": "Call me Rivera",
                        "document": "Harbor Notes",
                    }],
                    "claims": [{
                        "topic": "Work",
                        "fact": "Opened the archive.",
                        "epistemic_status": "verified_fact",
                        "held_by": "",
                        "resolution": "",
                        "document": "Harbor Notes",
                        "quote": "Alex Rivera opened the archive before dawn.",
                        "resolution_quote": "",
                    }],
                    "relationships": [{
                        "target": "Harbor Bureau",
                        "relation": "works_at",
                        "qualification": "",
                        "document": "Harbor Notes",
                        "quote": "Alex Rivera opened the archive before dawn.",
                    }],
                }],
            },
            {
                "document_title": "Northwind Ledger",
                "roster": [{
                    "canonical_name": "Rivera",
                    "entity_class": "person",
                    "aliases": ["Alex Rivera"],
                    "disambiguation": "",
                    "documents": ["Northwind Ledger"],
                }, {
                    "canonical_name": "Harbor Bureau",
                    "entity_class": "publication",
                    "aliases": ["the Bureau"],
                    "disambiguation": "printed circular",
                    "documents": ["Northwind Ledger"],
                }],
                "cards": [{
                    "canonical_name": "Rivera",
                    "entity_class": "person",
                    "aliases": [{
                        "name": "Rivera",
                        "context": "short name",
                        "quote": "Call me Rivera",
                        "document": "Harbor Notes",
                    }, {
                        "name": "A. Rivera",
                        "context": "initials",
                        "quote": "A. Rivera logged the serial number",
                        "document": "Northwind Ledger",
                    }],
                    "claims": [{
                        "topic": "Work",
                        "fact": "Opened the archive.",
                        "epistemic_status": "verified_fact",
                        "held_by": "",
                        "resolution": "",
                        "document": "Harbor Notes",
                        "quote": "Alex Rivera opened the archive before dawn.",
                        "resolution_quote": "",
                    }, {
                        "topic": "Work",
                        "fact": "Logged the serial number.",
                        "epistemic_status": "verified_fact",
                        "held_by": "",
                        "resolution": "",
                        "document": "Northwind Ledger",
                        "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                        "resolution_quote": "",
                    }],
                    "relationships": [{
                        "target": "Harbor Bureau",
                        "relation": "works_at",
                        "qualification": "",
                        "document": "Harbor Notes",
                        "quote": "Alex Rivera opened the archive before dawn.",
                    }],
                }],
            },
        ])
        person_cards = [card for card in merged["cards"] if card["entity_class"] == "person"]
        self.assertEqual(len(person_cards), 1)
        self.assertEqual(person_cards[0]["canonical_name"], "Alex Rivera")
        alias_keys = {(alias["name"].casefold(), alias.get("document")) for alias in person_cards[0]["aliases"]}
        self.assertEqual(len(alias_keys), len(person_cards[0]["aliases"]))
        claim_keys = {
            (claim["fact"].casefold(), claim["quote"].casefold(), claim["document"].casefold())
            for claim in person_cards[0]["claims"]
        }
        self.assertEqual(len(claim_keys), len(person_cards[0]["claims"]))
        self.assertEqual(len(person_cards[0]["claims"]), 2)
        self.assertEqual(len(person_cards[0]["relationships"]), 1)
        self.assertTrue(all(claim.get("document") for claim in person_cards[0]["claims"]))
        bureau_classes = {
            row["entity_class"]
            for row in merged["roster"]
            if "bureau" in row["canonical_name"].casefold()
        }
        self.assertEqual(bureau_classes, {"organization", "publication"})
        names = [card["canonical_name"].casefold() for card in merged["cards"]]
        self.assertEqual(len(names), len(set(names)))

    def test_document_strict_grounding_rejects_cross_document_quotes(self):
        mismatch = ground_quote(
            "Mira Chen stored the brass key in the archive drawer after the inventory count.",
            self.sources,
            "Northwind Ledger",
        )
        self.assertEqual(mismatch["status"], "mismatched")
        self.assertEqual(mismatch["error"], "quotation document mismatch")
        matched = ground_quote(
            "Mira Chen stored the brass key in the archive drawer after the inventory count.",
            self.sources,
            "Harbor Notes",
        )
        self.assertEqual(matched["status"], "matched")
        self.assertEqual(matched["span"]["passage_id"], "p-notes-2")
        cards = [{
            "canonical_name": "Mira Chen",
            "entity_class": "person",
            "aliases": [{
                "name": "Chen",
                "context": "surname",
                "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                "document": "Northwind Ledger",
            }],
            "claims": [],
            "relationships": [],
        }]
        grounding = ground_cards(cards, self.sources, workers=1, check_attribution=False)
        self.assertEqual(grounding["quotes"][0]["status"], "mismatched")
        self.assertEqual(grounding["quotes"][0]["error"], "quotation document mismatch")

    def test_merge_prevents_same_document_and_ambiguous_alias_collapse(self):
        merged = merge_per_document_cards([
            {
                "document_title": "Harbor Notes",
                "roster": [
                    {"canonical_name": "Sora Lin", "entity_class": "person", "aliases": ["Ferry Ghost", "Nora Bell"]},
                    {"canonical_name": "Kael Lin", "entity_class": "person", "aliases": ["Nora Bell", "Kael"]},
                    {"canonical_name": "Orin Vance", "entity_class": "person", "aliases": ["Ferry Ghost"]},
                    {"canonical_name": "Alex Rivera", "entity_class": "person", "aliases": ["Alex M. Rivera"]},
                ],
                "cards": [
                    {
                        "canonical_name": "Sora Lin",
                        "entity_class": "person",
                        "aliases": [
                            {"name": "Ferry Ghost", "context": "nickname", "quote": "Sora was called Ferry Ghost."},
                            {"name": "Nora Bell", "context": "disguise", "quote": "Sora used the passport of Nora Bell."},
                        ],
                        "claims": [],
                        "relationships": [],
                    },
                    {
                        "canonical_name": "Kael Lin",
                        "entity_class": "person",
                        "aliases": [
                            {"name": "Nora Bell", "context": "borrowed alias", "quote": "Kael was mistaken for Nora Bell."},
                        ],
                        "claims": [],
                        "relationships": [{"target": "Sora Lin", "relation": "cousin", "qualification": "", "quote": "Kael helped Sora."}],
                    },
                    {
                        "canonical_name": "Orin Vance",
                        "entity_class": "person",
                        "aliases": [
                            {"name": "Ferry Ghost", "context": "mistaken alias", "quote": "Orin spoke of the Ferry Ghost."},
                        ],
                        "claims": [],
                        "relationships": [],
                    },
                    {
                        "canonical_name": "Alex Rivera",
                        "entity_class": "person",
                        "aliases": [{"name": "Alex M. Rivera", "context": "full name", "quote": "Alex M. Rivera signed the log."}],
                        "claims": [],
                        "relationships": [],
                    },
                ],
            },
            {
                "document_title": "Northwind Ledger",
                "roster": [
                    {"canonical_name": "Sora Lin", "entity_class": "person", "aliases": ["Sora"]},
                    {"canonical_name": "Orin Vance", "entity_class": "person", "aliases": ["Captain Vance"]},
                    {"canonical_name": "Alex M. Rivera", "entity_class": "person", "aliases": ["Alex Rivera"]},
                ],
                "cards": [
                    {"canonical_name": "Sora Lin", "entity_class": "person", "aliases": [], "claims": [], "relationships": []},
                    {"canonical_name": "Orin Vance", "entity_class": "person", "aliases": [], "claims": [], "relationships": []},
                    {"canonical_name": "Alex M. Rivera", "entity_class": "person", "aliases": [{"name": "Alex Rivera", "context": "short", "quote": "Alex Rivera arrived."}], "claims": [], "relationships": []},
                ],
            },
        ])
        card_names = {c["canonical_name"] for c in merged["cards"]}
        # Same-document distinct people must stay separate despite noisy shared aliases
        self.assertIn("Sora Lin", card_names)
        self.assertIn("Kael Lin", card_names)
        self.assertIn("Orin Vance", card_names)
        # Disjoint-document canonical-to-alias person pair merges cleanly
        self.assertEqual(len(card_names), 4)
        self.assertIn("Alex M. Rivera", card_names)
        self.assertNotIn("Alex Rivera", card_names)

    def test_attribution_rejected_alias_does_not_emit_orphan_nickname_claim(self):
        # Owner card exists on p-ledger-1, but alias quote comes from a passage mentioning only Mira Chen.
        cards = [{
            "canonical_name": "Alex Rivera",
            "entity_class": "person",
            "aliases": [{
                "name": "Wrong Alias",
                "context": "misattributed",
                "quote": "Mira Chen stored the brass key in the archive drawer after the inventory count.",
                "document": "Harbor Notes",
            }],
            "claims": [{
                "topic": "Work",
                "fact": "Alex Rivera opened the brass key cabinet before dawn.",
                "epistemic_status": "verified_fact",
                "held_by": "",
                "resolution": "",
                "document": "Northwind Ledger",
                "quote": "Alex Rivera opened the brass key cabinet before dawn and logged the serial number.",
                "resolution_quote": "",
            }],
            "relationships": [],
        }]
        with tempfile.TemporaryDirectory() as tmp:
            built = build_teacher_artifact(
                cards=cards,
                sources=self.sources,
                root=Path(tmp),
                collection=self.fixture["collection"],
                corpus=corpus_id(),
                corpus_checksum=self.fixture["corpus_checksum"],
            )
            self.assertEqual(built["projection"]["format"], "entity-claims-v2")
            ev_ids = {e["id"] for e in built["data"]["evidence"]}
            for cl in built["data"]["claims"]:
                for sid in cl.get("support") or []:
                    self.assertIn(sid, ev_ids)


if __name__ == "__main__":
    unittest.main()
