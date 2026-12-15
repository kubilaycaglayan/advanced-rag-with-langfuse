"""Outcome enrichment and scored-run summaries for index access traces."""
from __future__ import annotations

from typing import Any


def enrich_access_events(events: list[dict[str, Any]], *, item_id: str, run_id: str,
                         trace_id: str | None, passage_ids: list[str],
                         correctness_score: float | None) -> None:
    """Attach final answer outcomes after evaluation, without inventing missing scores."""
    cited_ids = [str(value).casefold() for value in passage_ids]
    for event in events:
        event["trace_id"] = trace_id
        event["question_id"] = str(item_id)
        event["run_id"] = run_id
        returned = [str(value) for value in event.get("returned_passage_ids", [])]
        overlap = [pid for pid in returned if any(pid.casefold().startswith(cite) for cite in cited_ids)]
        event["final_citation_overlap"] = overlap
        event["correctness_score"] = correctness_score
        if correctness_score is None:
            event["usefulness_classification"] = None
        elif not overlap or correctness_score <= 0.5:
            event["usefulness_classification"] = "not_useful_under_rule"
        elif any(event.get("first_seen_by_question", {}).get(pid, False) for pid in overlap):
            event["usefulness_classification"] = "useful_new_cited_evidence"
        else:
            event["usefulness_classification"] = "useful_repeated_cited_evidence"


def build_index_observability(item_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize only successfully scored answers; keep physical and logical counts separate."""
    scored_rows = [row for row in item_results
                   if not row.get("failed") and row.get("correctness_score") is not None]
    scored_events = [event for row in scored_rows
                     for event in ((row.get("output") or {}).get("index_access_events") or [])]
    indexes: dict[str, dict[str, Any]] = {}
    methods: dict[str, dict[str, Any]] = {}
    questions: dict[str, dict[str, Any]] = {
        str(row["item_id"]): {
            "correctness_score": row["correctness_score"], "logical_accesses": 0,
            "useful_accesses": 0, "not_useful_accesses": 0,
            "first_cited_evidence_offset_s": None,
        } for row in scored_rows
    }
    for event in scored_events:
        index_id = str(event.get("index_id") or "unknown")
        bucket = indexes.setdefault(index_id, {
            "logical_accesses": 0, "question_ids": set(), "useful_new_cited_evidence": 0,
            "useful_repeated_cited_evidence": 0, "not_useful_under_rule": 0,
            "logical_latency_ms": 0.0, "by_method": {}, "cache_outcomes": {},
            "source_cache_outcomes": {}, "by_stage": {}, "by_tool_position": {},
        })
        bucket["logical_accesses"] += 1
        bucket["question_ids"].add(event.get("question_id"))
        duration = float(event.get("inner_latency_ms") or 0.0)
        bucket["logical_latency_ms"] += duration
        cache_status = str(event.get("cache_status") or "not_applicable")
        bucket["cache_outcomes"][cache_status] = bucket["cache_outcomes"].get(cache_status, 0) + 1
        source_cache_status = event.get("source_cache_status")
        if source_cache_status:
            bucket["source_cache_outcomes"][source_cache_status] = (
                bucket["source_cache_outcomes"].get(source_cache_status, 0) + 1)
        classification = event.get("usefulness_classification")
        if classification in bucket:
            bucket[classification] += 1
        method = str(event.get("access_method") or "unknown")
        bucket["by_method"][method] = bucket["by_method"].get(method, 0) + 1
        stage = str(event.get("stage") or "unknown")
        bucket["by_stage"][stage] = bucket["by_stage"].get(stage, 0) + 1
        if event.get("tool_name"):
            position = f"{event.get('tool_ordinal')}:{event.get('tool_name')}"
            bucket["by_tool_position"][position] = bucket["by_tool_position"].get(position, 0) + 1
        method_bucket = methods.setdefault(method, {"logical_accesses": 0, "logical_latency_ms": 0.0})
        method_bucket["logical_accesses"] += 1
        method_bucket["logical_latency_ms"] += duration
        question_id = str(event.get("question_id") or "unknown")
        question = questions.setdefault(question_id, {
            "correctness_score": event.get("correctness_score"), "logical_accesses": 0,
            "useful_accesses": 0, "not_useful_accesses": 0,
            "first_cited_evidence_offset_s": None,
        })
        question["logical_accesses"] += 1
        if (classification or "").startswith("useful_"):
            question["useful_accesses"] += 1
        elif classification == "not_useful_under_rule":
            question["not_useful_accesses"] += 1
        if event.get("final_citation_overlap"):
            offset = event.get("response_end_offset_s")
            if offset is not None and (question["first_cited_evidence_offset_s"] is None
                                       or offset < question["first_cited_evidence_offset_s"]):
                question["first_cited_evidence_offset_s"] = offset
    for bucket in indexes.values():
        bucket["distinct_questions"] = len(bucket["question_ids"])
        bucket["question_ids"] = sorted(value for value in bucket["question_ids"] if value is not None)

    qdrant_rows = [request for row in scored_rows
                   for request in ((row.get("output") or {}).get("qdrant_requests") or [])]
    qdrant_methods: dict[str, dict[str, Any]] = {}
    qdrant_collections: dict[str, dict[str, Any]] = {}
    for request in qdrant_rows:
        method = str(request.get("request_method") or "unknown")
        duration = float(request.get("duration_ms") or 0.0)
        method_bucket = qdrant_methods.setdefault(method, {"requests": 0, "duration_ms": 0.0})
        method_bucket["requests"] += 1
        method_bucket["duration_ms"] += duration
        collection = str(request.get("collection") or "unknown")
        collection_bucket = qdrant_collections.setdefault(collection, {})
        collection_method = collection_bucket.setdefault(method, {"requests": 0, "duration_ms": 0.0})
        collection_method["requests"] += 1
        collection_method["duration_ms"] += duration
    return {
        "scored_logical_access_count": len(scored_events),
        "scored_question_count": len(scored_rows),
        "distinct_questions_using_any_index": len({event.get("question_id") for event in scored_events}),
        "all_indexes": {
            "logical_accesses": len(scored_events),
            "distinct_questions": len({event.get("question_id") for event in scored_events}),
            "useful_new_cited_evidence": sum(event.get("usefulness_classification") == "useful_new_cited_evidence" for event in scored_events),
            "useful_repeated_cited_evidence": sum(event.get("usefulness_classification") == "useful_repeated_cited_evidence" for event in scored_events),
            "not_useful_under_rule": sum(event.get("usefulness_classification") == "not_useful_under_rule" for event in scored_events),
            "logical_latency_ms": sum(float(event.get("inner_latency_ms") or 0.0) for event in scored_events),
        },
        "indexes": indexes, "logical_accesses_by_method": methods,
        "per_question": questions, "qdrant_api_requests": qdrant_methods,
        "qdrant_requests_by_collection": qdrant_collections,
        "qdrant_request_count": len(qdrant_rows),
    }
