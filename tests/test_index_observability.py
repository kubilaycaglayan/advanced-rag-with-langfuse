"""Question-scoped logical-access and physical-request telemetry contracts."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.index_observability import access_parent, attribution, compact_access_batch, expand_compact_access_batch, find_access_id, qdrant_call, question_scope, record_access, run_access, snapshot
from app.entity_cards.readers import record_entity_lookup


class IndexObservabilityTests(unittest.TestCase):
    def test_logical_access_keeps_attribution_cache_and_first_seen(self):
        with question_scope(question_id="item-1", run_id="run-1") as context:
            with attribution(stage="prefill"):
                run_access(index_id="passage_collection:passages", access_method="bm25_keyword_search",
                           access_kind="search", operation=lambda: ["p1", "p2"],
                           passage_ids=lambda rows: rows, cache_status="miss",
                           source_cache_status="memory_miss")
            with attribution(stage="tool", model_turn=2, tool_name="read_passage", tool_ordinal=3,
                             tool_observation_id="obs-3"):
                run_access(index_id="passage_collection:passages", access_method="passage_read",
                           access_kind="id_read", operation=lambda: ["p2", "p3"],
                           passage_ids=lambda rows: rows, cache_status="hit")
            events = context.events
            self.assertEqual(events[0]["stage"], "prefill")
            self.assertIsNone(events[0]["tool_ordinal"])
            self.assertEqual(events[0]["source_cache_status"], "memory_miss")
            self.assertEqual(events[1]["model_turn"], 2)
            self.assertEqual(events[1]["tool_ordinal"], 3)
            self.assertEqual(events[1]["tool_observation_id"], "obs-3")
            self.assertEqual(events[1]["first_seen_by_question"], {"p2": False, "p3": True})
            self.assertEqual(events[1]["parent_access_id"], None)
            self.assertGreaterEqual(events[1]["inner_latency_ms"], 0)

    def test_exception_is_recorded_and_original_exception_propagates(self):
        with question_scope(question_id="item-2") as context:
            with self.assertRaisesRegex(RuntimeError, "backend failed"):
                run_access(index_id="passage_collection:passages", access_method="passage_read",
                            access_kind="id_read", operation=lambda: (_ for _ in ()).throw(RuntimeError("backend failed")))
            self.assertEqual(context.events[0]["status"], "error")
            self.assertIn("backend failed", context.events[0]["error"])

    def test_qdrant_request_links_to_logical_parent_and_records_pages(self):
        page = ([SimpleNamespace(id="p1"), SimpleNamespace(id="p2")], "next-page")
        with question_scope(question_id="item-3") as context:
            run_access(index_id="passage_collection:passages", access_method="passage_read",
                       access_kind="scan", operation=lambda: qdrant_call("scroll", "passages", lambda: page))
            request = context.requests[0]
            self.assertEqual(request["parent_access_id"], context.events[0]["access_id"])
            self.assertEqual(request["page_number"], 1)
            self.assertEqual(request["continuation_marker"], "next-page")
            self.assertEqual(request["result_ids"], ["p1", "p2"])

    def test_nested_scene_member_access_links_to_the_matching_search(self):
        with question_scope(question_id="nested") as context:
            run_access(index_id="scene_collection:scenes", access_method="dense_scene_search",
                       access_kind="search", operation=lambda: ["s1", "s2"],
                       index_ids=lambda rows: rows, passage_ids=lambda rows: ["p1", "p2"])
            parent_id = find_access_id(access_method="dense_scene_search", returned_index_id="s2")
            with access_parent(parent_id):
                run_access(index_id="passage_collection:passages", access_method="passage_read",
                           access_kind="member_read", operation=lambda: ["p2"],
                           passage_ids=lambda rows: rows)
            self.assertEqual(context.events[1]["parent_access_id"], context.events[0]["access_id"])

    def test_snapshot_without_scope_is_empty(self):
        self.assertEqual(snapshot(), {"index_access_events": [], "qdrant_requests": []})

    def test_compact_batch_deduplicates_event_data_without_mutating_source(self):
        provenance = {"claim-1": ["passage-a", "passage-b"]}
        source = {"index_access_events": [
            {"access_id": "1", "provenance": provenance, "returned_passage_ids": ["passage-a"],
             "returned_index_ids": ["claim-1"], "result_order": ["passage-a"],
             "first_seen_by_question": {"passage-a": True}, "final_citation_overlap": []},
            {"access_id": "2", "provenance": provenance, "returned_passage_ids": ["passage-b"],
             "returned_index_ids": ["claim-1"], "result_order": ["passage-b"],
             "first_seen_by_question": {"passage-b": False}, "final_citation_overlap": ["passage-b"]},
            {"access_id": "3", "provenance": {}, "returned_passage_ids": [],
             "returned_index_ids": [], "result_order": [], "first_seen_by_question": {},
             "final_citation_overlap": []},
        ], "qdrant_requests": []}

        compacted = compact_access_batch(source)

        self.assertEqual(len(compacted["event_data_table"]), 3)
        reference = compacted["index_access_events"][0]["event_data_ref"]
        self.assertNotEqual(compacted["index_access_events"][1]["event_data_ref"], reference)
        self.assertEqual(compacted["event_data_table"][reference]["provenance"], provenance)
        self.assertNotIn("provenance", compacted["index_access_events"][0])
        self.assertNotIn("returned_passage_ids", compacted["index_access_events"][0])
        self.assertEqual(compacted["index_access_events"][2]["access_id"], "3")
        self.assertIn("provenance", compacted["event_data_table"][compacted["index_access_events"][2]["event_data_ref"]])
        self.assertEqual(source["index_access_events"][0]["provenance"], provenance)
        self.assertEqual(expand_compact_access_batch(compacted), source)

    def test_entity_artifact_read_and_selected_claim_lookup_are_separate(self):
        with question_scope(question_id="entity-item") as context:
            artifact = record_access(index_id="entity_cards:artifact@checksum",
                                     access_method="entity_card_artifact_read",
                                     access_kind="artifact_read", cache_status="memory_hit")
            lookup = record_entity_lookup(index_ids=["entity-1", "claim-7"],
                                          provenance={"claim-7": ["passage-2"]},
                                          started=0.0)

        self.assertEqual(artifact["returned_index_ids"], [])
        self.assertEqual(artifact["provenance"], {})
        self.assertEqual(lookup["access_method"], "entity_card_lookup")
        self.assertEqual(lookup["parent_access_id"], artifact["access_id"])
        self.assertEqual(lookup["returned_index_ids"], ["entity-1", "claim-7"])
        self.assertEqual(lookup["returned_passage_ids"], ["passage-2"])
        self.assertGreaterEqual(context.metrics_collection_ms, 0.0)

    def test_dense_cache_hit_is_one_logical_access_and_no_qdrant_request(self):
        from app.retrieval.search import query_points_cached
        client = SimpleNamespace(query_points=lambda **kwargs: self.fail("cache hit must not call Qdrant"))
        with question_scope(question_id="item-cache") as context:
            def cache_hit(*args, **kwargs):
                kwargs["on_cache_status"]("hit")
                return [{"id": "p-cached", "payload": {"text": "passage"}, "score": 0.8}]
            with patch("app.retrieval.search._cache_value", side_effect=cache_hit):
                points = query_points_cached(client, "passages-v1", [0.1], 3, "query")
            self.assertEqual([point.id for point in points], ["p-cached"])
            self.assertEqual(len(context.events), 1)
            self.assertEqual(context.events[0]["cache_status"], "hit")
            self.assertEqual(context.events[0]["returned_passage_ids"], ["p-cached"])
            self.assertEqual(context.requests, [])

    def test_dense_empty_result_is_inspectable(self):
        from app.retrieval.search import query_points_cached
        client = SimpleNamespace(query_points=lambda **kwargs: SimpleNamespace(points=[]))
        with question_scope(question_id="item-empty") as context:
            points = query_points_cached(client, "passages-v1", [0.1], 3, "query")
            self.assertEqual(points, [])
            self.assertEqual(context.events[0]["status"], "empty")
            self.assertEqual(context.requests[0]["status"], "empty")


if __name__ == "__main__":
    unittest.main()
