"""Scored-run index-report joins and exclusive populations."""
import unittest

from app.experiments.index_report import build_index_observability, enrich_access_events


class IndexReportTests(unittest.TestCase):
    def test_outcome_enrichment_uses_citation_prefix_and_strict_score_rule(self):
        events = [
            {"returned_passage_ids": ["passage-full-a"], "first_seen_by_question": {"passage-full-a": True}},
            {"returned_passage_ids": ["passage-full-a"], "first_seen_by_question": {"passage-full-a": False}},
            {"returned_passage_ids": ["passage-full-b"], "first_seen_by_question": {"passage-full-b": True}},
        ]
        enrich_access_events(events, item_id="q1", run_id="run1", trace_id="trace1",
                             passage_ids=["passage-full-a"], correctness_score=0.50001)
        self.assertEqual([event["usefulness_classification"] for event in events], [
            "useful_new_cited_evidence", "useful_repeated_cited_evidence", "not_useful_under_rule"])
        self.assertEqual(events[0]["final_citation_overlap"], ["passage-full-a"])
        self.assertEqual((events[0]["question_id"], events[0]["run_id"], events[0]["trace_id"]),
                         ("q1", "run1", "trace1"))
        enrich_access_events(events, item_id="q1", run_id="run1", trace_id="trace1",
                             passage_ids=["passage-full-a"], correctness_score=0.5)
        self.assertTrue(all(event["usefulness_classification"] == "not_useful_under_rule" for event in events))

    def test_summary_excludes_unscored_and_failed_items_and_separates_qdrant(self):
        event = {"question_id": "q1", "index_id": "passages:c1", "access_method": "bm25_keyword_search",
                 "stage": "prefill", "inner_latency_ms": 12.5, "cache_status": "miss",
                 "source_cache_status": "memory_miss", "usefulness_classification": "useful_new_cited_evidence",
                 "final_citation_overlap": ["p1"], "response_end_offset_s": 0.75}
        report = build_index_observability([
            {"item_id": "q1", "correctness_score": 0.9, "output": {
                "index_access_events": [event], "qdrant_requests": [
                    {"request_method": "scroll", "collection": "c1", "duration_ms": 4.0}] }},
            {"item_id": "q2", "correctness_score": None, "output": {
                "index_access_events": [{"index_id": "passages:c1"}], "qdrant_requests": [
                    {"request_method": "query_points", "collection": "c1", "duration_ms": 9.0}]}},
            {"item_id": "q3", "correctness_score": 1.0, "failed": True, "output": {
                "index_access_events": [{"index_id": "passages:c1"}], "qdrant_requests": []}},
        ])
        self.assertEqual(report["scored_logical_access_count"], 1)
        self.assertEqual(report["scored_question_count"], 1)
        self.assertEqual(report["indexes"]["passages:c1"]["distinct_questions"], 1)
        self.assertEqual(report["indexes"]["passages:c1"]["cache_outcomes"], {"miss": 1})
        self.assertEqual(report["per_question"]["q1"]["first_cited_evidence_offset_s"], 0.75)
        self.assertEqual(report["qdrant_request_count"], 1)
        self.assertEqual(report["qdrant_api_requests"], {"scroll": {"requests": 1, "duration_ms": 4.0}})
        self.assertEqual(report["qdrant_requests_by_collection"]["c1"]["scroll"]["requests"], 1)

    def test_missing_score_has_no_usefulness_category(self):
        events = [{"returned_passage_ids": ["p1"], "first_seen_by_question": {"p1": True}}]
        enrich_access_events(events, item_id="q1", run_id="run1", trace_id=None,
                             passage_ids=["p1"], correctness_score=None)
        self.assertIsNone(events[0]["usefulness_classification"])
        self.assertIsNone(events[0]["correctness_score"])


if __name__ == "__main__":
    unittest.main()
