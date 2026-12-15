"""Inspect passage and scene retrieval using the released pipeline configuration."""
from functools import lru_cache
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.agent.prechecks import inspect_question_names
from app.agent.tools.entities import find_names
from app.agent.tools.search import semantic_rankings
from app.indexing.scenes import scene_collection
from app.models.retrieval import encode_query, reranker
from app.pipelines.resolver import resolve
from app.retrieval.search import keyword_index, keyword_search, keywords, name_pairs, qdrant_client

router = APIRouter()
logger = logging.getLogger(__name__)
CONTEXTUAL_BASELINE = "millennium_books_a7ebc5a988df037cd2ee"
CONTEXTUAL_COLLECTION = f"{CONTEXTUAL_BASELINE}_scenes_3c3187c02de5_context2"


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=10)


class SemanticSearchRequest(SearchRequest):
    collection: str


class ContextualSearchRequest(SearchRequest):
    ranking: Literal["cosine", "reranked"] = "cosine"


@lru_cache(maxsize=1)
def pipeline():
    # Retrieval inspection follows the deployed app catalog. The visualization
    # snapshot may be older or newer than a hard-coded pipeline release.
    return resolve()


@router.post("/retrieval/semantic-search")
def semantic_search(request: SemanticSearchRequest):
    query = request.query.strip()
    if not query:
        raise HTTPException(400, "Enter a search query.")
    try:
        resolved = pipeline()
        collection = resolved.index["collection"]
        if request.collection != collection:
            raise HTTPException(409, "Semantic search requires the active passage snapshot.")
        candidates, hits = semantic_rankings(resolved.config, collection, query, request.k)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Passage semantic search failed")
        raise HTTPException(503, f"{resolved.version} semantic search is unavailable.") from exc
    fields = ("id", "book", "chapter", "text", "cosine_similarity", "score")
    return {
        "pipeline": resolved.version,
        "collection": collection,
        "candidates": [{field: row[field] for field in fields} for row in candidates],
        "hits": [row["id"] for row in hits],
    }

@router.post("/retrieval/scene-search")
def scene_search(request: SemanticSearchRequest):
    query = request.query.strip()
    if not query:
        raise HTTPException(400, "Enter a search query.")
    try:
        resolved = pipeline()
        config = resolved.config
        collection = scene_collection(resolved.index["collection"], config)
        if request.collection != collection:
            raise HTTPException(409, "Semantic search requires the active scene snapshot.")
        vector = encode_query(query, config.embedding_model.name, config.embedding_model.revision)
        hits = qdrant_client().query_points(
            collection_name=collection, query=vector, limit=request.k, with_payload=False,
        ).points
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Scene semantic search failed")
        raise HTTPException(503, f"{resolved.version} scene search is unavailable.") from exc
    return {
        "pipeline": resolved.version,
        "collection": collection,
        "hits": [{"id": str(hit.id), "cosine_similarity": hit.score} for hit in hits],
    }


def passage_query(request: SemanticSearchRequest) -> tuple[str, str]:
    query = request.query.strip()
    if not query:
        raise HTTPException(400, "Enter a query.")
    collection = pipeline().index["collection"]
    if request.collection != collection:
        raise HTTPException(409, "This lookup requires the active passage snapshot.")
    return query, collection


@router.post("/retrieval/keyword-search")
def inspect_keywords(request: SemanticSearchRequest):
    query, collection = passage_query(request)
    terms = list(dict.fromkeys(keywords(query)))
    _, _, _, frequencies = keyword_index(collection)
    hits = []
    for row in keyword_search(query, collection, request.k):
        passage_terms = set(keywords(row["text"]))
        hit = {field: row[field] for field in ("id", "book", "chapter", "text", "keyword_score")}
        hit["matched_terms"] = [term for term in terms if term in passage_terms]
        hits.append(hit)
    return {
        "pipeline": pipeline().version,
        "collection": collection,
        "terms": [{"term": term, "passages": frequencies[term]} for term in terms],
        "hits": hits,
    }


@router.post("/retrieval/name-lookup")
def inspect_name_lookup(request: SemanticSearchRequest):
    query, collection = passage_query(request)
    lookup = find_names(query, collection)
    pairs, _ = name_pairs(collection)
    for match in lookup["matches"]:
        match["pair_occurrences"] = pairs.get(match["book_spelling"], ("", 0, 0))[2]
    return {"pipeline": pipeline().version, "collection": collection, **lookup}


@router.post("/retrieval/question-names")
def inspect_question(request: SemanticSearchRequest):
    question, collection = passage_query(request)
    normalized, replacements = inspect_question_names(question, collection)
    return {
        "pipeline": pipeline().version,
        "collection": collection,
        "question": question,
        "normalized": normalized,
        "replacements": replacements,
    }


@router.post("/retrieval/contextual-search")
def contextual_search(request: ContextualSearchRequest):
    query = request.query.strip()
    if not query:
        raise HTTPException(400, "Enter a search query.")
    try:
        client = qdrant_client()
        collections = (CONTEXTUAL_BASELINE, CONTEXTUAL_COLLECTION)
        for collection in collections:
            if not client.collection_exists(collection):
                raise HTTPException(503, f"Comparison collection is unavailable: {collection}")

        resolved = pipeline()
        config = resolved.config
        vector = encode_query(query, config.embedding_model.name, config.embedding_model.revision)
        use_reranker = request.ranking == "reranked"
        limit = max(30, request.k * 5) if use_reranker else request.k
        results = []
        for collection in collections:
            points = client.query_points(
                collection_name=collection, query=vector, limit=limit,
                with_payload=["book", "chapter", "text", "context"],
            ).points
            rows = [
                {**point.payload, "id": str(point.id), "cosine_similarity": point.score, "cosine_rank": rank}
                for rank, point in enumerate(points, start=1)
            ]
            if use_reranker and rows:
                pairs = [
                    (query, f"{row['context']}\n{row['text']}" if row.get("context") else row["text"])
                    for row in rows
                ]
                scores = reranker(config.reranker_model.name, config.reranker_model.revision).predict(
                    pairs, show_progress_bar=False,
                )
                for row, score in zip(rows, scores):
                    row["rerank_score"] = float(score)
                rows.sort(key=lambda row: row["rerank_score"], reverse=True)
            results.append(rows[:request.k])

        plain, contextual = results
        contexts = {row["id"]: row.get("context") for row in contextual}
        missing = [row["id"] for row in plain if row["id"] not in contexts]
        if missing:
            records = client.retrieve(collection_name=CONTEXTUAL_COLLECTION, ids=missing, with_payload=["context"])
            contexts.update((str(record.id), (record.payload or {}).get("context")) for record in records)
        for row in plain:
            row["context"] = contexts.get(row["id"])
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Contextual passage comparison failed")
        raise HTTPException(503, "Contextual passage comparison is unavailable.") from exc
    return {
        "model_pipeline": resolved.version,
        "ranking": request.ranking,
        "candidate_limit": limit,
        "plain_collection": CONTEXTUAL_BASELINE,
        "contextual_collection": CONTEXTUAL_COLLECTION,
        "plain": plain,
        "contextual": contextual,
    }
