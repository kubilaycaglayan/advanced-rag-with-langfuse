"""Inspect passage and scene retrieval using the released pipeline configuration."""
from functools import lru_cache
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.agent.prechecks import inspect_question_names
from app.agent.tools.entities import find_names
from app.agent.tools.search import semantic_rankings
from app.indexing.scenes import scene_collection
from app.models.retrieval import encode_query
from app.pipelines.resolver import resolve
from app.retrieval.search import keyword_index, keyword_search, keywords, name_pairs, qdrant_client

router = APIRouter()
logger = logging.getLogger(__name__)


class SemanticSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=10)
    collection: str


@lru_cache(maxsize=1)
def pipeline():
    return resolve("v2.20")


@router.post("/retrieval/semantic-search")
def semantic_search(request: SemanticSearchRequest):
    query = request.query.strip()
    if not query:
        raise HTTPException(400, "Enter a search query.")
    try:
        resolved = pipeline()
        collection = resolved.index["collection"]
        if request.collection != collection:
            raise HTTPException(409, "Semantic search requires the v2.20 passage snapshot.")
        candidates, hits = semantic_rankings(resolved.config, collection, query, request.k)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Passage semantic search failed")
        raise HTTPException(503, "v2.20 semantic search is unavailable.") from exc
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
            raise HTTPException(409, "Semantic search requires the v2.20 scene snapshot.")
        vector = encode_query(query, config.embedding_model.name, config.embedding_model.revision)
        hits = qdrant_client().query_points(
            collection_name=collection, query=vector, limit=request.k, with_payload=False,
        ).points
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Scene semantic search failed")
        raise HTTPException(503, "v2.20 scene search is unavailable.") from exc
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
        raise HTTPException(409, "This lookup requires the v2.20 passage snapshot.")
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
