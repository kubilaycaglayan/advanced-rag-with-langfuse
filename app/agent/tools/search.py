"""agent / tools / search responsibilities."""
from __future__ import annotations

from app.agent.protocol import _int
from app.agent.state import AgentState
from app.context.citations import _passage
from app.indexing.scenes import scene_collection
from app.index_observability import record_access
from app.retrieval.entities import name_hints
from app.models.retrieval import encode_query
from app.pipelines.config import ResolvedPipelineConfig
from app.retrieval.search import keyword_search
from app.retrieval.search import query_points_cached
from app.models.retrieval import reranker
from app.retrieval.queries import transform_query
from app.retrieval.search import qdrant_client
from typing import Any
import time


def semantic_rankings(config: ResolvedPipelineConfig, collection: str, query: str,
                      k: int, *, vector: list[float] | None = None,
                      quantized: bool = False) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return dense candidates in Qdrant order and the top cross-encoder hits."""
    if vector is None:
        vector = encode_query(query, config.embedding_model.name, config.embedding_model.revision)
    points = query_points_cached(qdrant_client(), collection, vector, max(30, k * 5), query)
    candidates = [dict(point.payload or {}) | {
        "id": str(point.id), "cosine_similarity": point.score,
    } for point in points]
    if not candidates:
        return [], []
    scores = reranker(config.reranker_model.name, config.reranker_model.revision, quantized=quantized).predict(
        [(query, row["text"]) for row in candidates], show_progress_bar=False)
    for row, score in zip(candidates, scores):
        row["score"] = float(score)
    hits = sorted(candidates, key=lambda row: row["score"], reverse=True)[:k]
    return candidates, hits


def _encode_query_for_state(state: "AgentState", query: str) -> list[float]:
    if getattr(state.settings, "parallel_retrieval_fastpath", False):
        cached = state.query_vector_cache.get(query)
        if cached is not None:
            return cached
        vec = encode_query(query, state.config.embedding_model.name, state.config.embedding_model.revision)
        state.query_vector_cache[query] = vec
        return vec
    return encode_query(query, state.config.embedding_model.name, state.config.embedding_model.revision)


def _semantic_rows(state: "AgentState", query: str, k: int) -> list[dict[str, Any]]:
    parallel = getattr(state.settings, "parallel_retrieval_fastpath", False)
    vec = _encode_query_for_state(state, query) if parallel else None
    _, hits = semantic_rankings(state.config, state.collection, query, k, vector=vec, quantized=parallel)
    return [{key: value for key, value in row.items() if key != "cosine_similarity"} for row in hits]


def _scene_points(state: "AgentState", query: str, k: int) -> tuple[list[tuple[Any, float]], str]:
    """Scene search: points and rerank scores, or an error string when the scene index is missing."""
    config = state.config
    name = scene_collection(state.collection, config)
    qdrant = qdrant_client()
    availability_started = time.perf_counter()
    if not qdrant.collection_exists(name):
        ended = time.perf_counter()
        record_access(index_id=f"scene_collection:{name}", access_method="dense_scene_search",
                      access_kind="search", status="error",
                      error="the scene index is not built for this collection",
                      started=availability_started, ended=ended)
        return [], "the scene index is not built for this collection"
    parallel = getattr(state.settings, "parallel_retrieval_fastpath", False)
    vector = _encode_query_for_state(state, query)
    points = query_points_cached(qdrant, name, vector,
                                  max(state.settings.scene_candidate_count, k * 4), query, index_kind="scene")
    if not points:
        return [], ""
    scores = reranker(config.reranker_model.name, config.reranker_model.revision, quantized=parallel).predict(
        [(query, point.payload["summary"]) for point in points], show_progress_bar=False)
    ranked = sorted(zip(points, (float(score) for score in scores)), key=lambda pair: pair[1], reverse=True)
    return ranked[:k], ""


def _format_search_hits(state: AgentState, rows: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    dedup = getattr(state.settings, "deduplicate_retrievals", False)
    hits = []
    for row in rows:
        short = str(row["id"])[:8].casefold()
        if dedup and short in state.shown_full_ids:
            hits.append({
                "id": short,
                "book": row.get("book"),
                "chapter": row.get("chapter"),
                "score": round(float(row.get("score") or 0.0), 3),
                "already_shown_in_full": True,
            })
        elif getattr(state.settings, "smart_index_tools", False):
            from app.agent.latency import query_centered_passage
            hits.append(query_centered_passage(row, state.settings.snippet_chars, query))
        else:
            hits.append(_passage(row, state.settings.snippet_chars))
    return hits


def _tool_semantic_search(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    if not query:
        return {"error": "query is required"}
    max_k = 6 if getattr(state.settings, "prune_unuseful_retrieval", False) else 10
    k = _int(args, "k", 5, 1, max_k)
    dedup = getattr(state.settings, "deduplicate_retrievals", False)
    cache_key = ("semantic_search", " ".join(query.casefold().split()), k)
    if dedup and cache_key in state.search_cache:
        return {**state.search_cache[cache_key], "deduplicated": True}
    prefetch_key = ("semantic_search", query, k)
    if getattr(state.settings, "parallel_retrieval_fastpath", False) and prefetch_key in state.tool_prefetch_cache:
        from app.agent.latency import merge_index_context
        rows, child_ctx = state.tool_prefetch_cache.pop(prefetch_key)
        merge_index_context(child_ctx)
    else:
        rows = _semantic_rows(state, query, k)
    if not rows:
        return {"query": query, "hits": []}
    state.remember(rows, query=query)
    hits = _format_search_hits(state, rows, query)
    payload: dict[str, Any] = {"query": query, "hits": hits}
    if not getattr(state.settings, "disable_unused_indexes", False):
        payload["name_hints"] = name_hints(state.collection, query)
    if dedup:
        state.search_cache[cache_key] = payload
    return payload


def _tool_keyword_search(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    if not query:
        return {"error": "query is required"}
    max_k = 6 if getattr(state.settings, "prune_unuseful_retrieval", False) else 10
    k = _int(args, "k", 5, 1, max_k)
    dedup = getattr(state.settings, "deduplicate_retrievals", False)
    cache_key = ("keyword_search", " ".join(query.casefold().split()), k)
    if dedup and cache_key in state.search_cache:
        return {**state.search_cache[cache_key], "deduplicated": True}
    rows = keyword_search(query, state.collection, k)
    if not rows:
        return {"query": query, "hits": [], "note": "no passage shares a content word with this query"}
    for row in rows:
        row["score"] = row["keyword_score"]
    state.remember(rows, query=query)
    hits = _format_search_hits(state, rows, query)
    payload: dict[str, Any] = {"query": query, "hits": hits}
    if not getattr(state.settings, "disable_unused_indexes", False):
        payload["name_hints"] = name_hints(state.collection, query)
    if dedup:
        state.search_cache[cache_key] = payload
    return payload


def _tool_expand_query(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or state.question).strip()
    hypothetical, alternatives, corrected = transform_query(query, state.config)
    return {"query": query, "hypothetical_document": hypothetical, "alternative_phrasings": alternatives,
            "grammar_corrected": corrected,
            "note": "search these phrasings with semantic_search; they are not evidence"}
