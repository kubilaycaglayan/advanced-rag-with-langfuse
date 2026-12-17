"""retrieval / moments responsibilities."""
from __future__ import annotations

from app.indexing.scenes import scene_collection
from app.models.retrieval import encode_query
from app.models.retrieval import reranker
from app.observability import observation as _observe
from app.observability import update as _update
from app.pipelines.config import ResolvedPipelineConfig
from app.retrieval.queries import prompted
from app.retrieval.search import complete_names
from app.retrieval.search import passage_position
from app.retrieval.search import query_points_cached
from app.index_observability import qdrant_call
from app.index_observability import current as _index_context
from app.index_observability import run_access as _run_access
from qdrant_client import QdrantClient
from qdrant_client import models
from typing import Any
import re


def _extract_explicit_moment(question: str) -> str:
    """Extract an explicit, self-contained temporal moment clause (when/while ...) without unresolved pronouns."""
    text = " ".join(str(question or "").split()).strip()
    match = re.search(r"\b(?:when|while)\s+(.+)", text, re.I)
    if not match:
        return ""
    clause = match.group(1).strip()
    # Drop trailing interrogative sentence ("... And then what did X say?")
    clause = re.split(r"[.?!]\s+(?:and\s+)?(?:then\s+)?(?:what|who|how|why|where)\b", clause, maxsplit=1, flags=re.I)[0]
    clause = clause.strip(" ?.!;,")
    if len(clause.split()) < 4:
        return ""
    # Do not bypass the LLM moment rewriter if the clause starts with an unresolved pronoun
    # or lacks an explicit proper-noun anchor that appeared before "when/while".
    if re.match(r"^(?:he|she|they|him|her|them|it)\b", clause, re.I):
        return ""
    return clause


def _moment_scene_hits(question: str, config: ResolvedPipelineConfig, collection: str, qdrant: QdrantClient,
                       evidence: list[dict[str, Any]], present: set[str],
                       *, quantized: bool = False, fast_moment: bool = False
                       ) -> tuple[list[dict[str, Any]], str]:
    """Passages of the scene that shows the moment the question asks about ("... when they first met in her house"),
    chosen by the generation model among the scenes whose summaries best match that moment. Returns them and the moment.

    A detail asked about at a moment (what someone wore, said or held) is often in a passage that names neither the
    people nor the moment, and the whole question matches the moment's scene poorly because it also describes the
    detail. So the moment is written out on its own and searched for, and the model reads the summaries found, in
    reading order, to choose (the cross-encoder cannot tell which of several similar scenes is the first one). The
    chosen window and the window that continues it are added, so a detail just past the window's end is kept. Nothing
    is added when the question names no moment, no summary shows it, or the evidence already holds a passage of it.
    """
    with _observe("moment description", input=question) as obs:
        moment = _extract_explicit_moment(question) if fast_moment else ""
        if not moment:
            reply = prompted("scene_moment_system", question, config, "moment description")
            # The reply also states the detail asked for (DETAIL: ...); asking for it separately keeps it out of the moment.
            moment = next((line.partition(":")[2].strip().strip('"') for line in reply.splitlines()
                           if line.strip().upper().startswith("MOMENT:")), "")
            if moment.casefold().rstrip(".") == "none":
                moment = ""
        # Summaries name people the way the books do, so a bare first name is completed as in retrieval.
        if moment and config.name_completion:
            moment = complete_names(moment, collection)
        _update(obs, output=moment or None)
    if not moment:
        return [], moment
    name = scene_collection(collection, config)
    vector = encode_query(moment, config.embedding_model.name, config.embedding_model.revision)
    found = query_points_cached(qdrant, name, vector, config.scene_search_hits, moment, index_kind="scene")
    if not found:
        return [], moment
    first = {str(point.id): dict(point.payload or {}) for point in qdrant_call("retrieve", collection, lambda: qdrant.retrieve(
        collection_name=collection, ids=[scene.payload["members"][0] for scene in found], with_payload=True))}
    found.sort(key=lambda scene: passage_position(first[scene.payload["members"][0]]))
    listing = "\n\n".join(f"[{n}] {first[scene.payload['members'][0]].get('book')}, {first[scene.payload['members'][0]].get('chapter') or 'chapter unknown'}: "
                          f"{scene.payload['summary']}" for n, scene in enumerate(found, 1))
    with _observe("moment scene choice", input={"moment": moment, "scenes": listing}) as obs:
        reply = prompted("scene_select_system", f"Moment: {moment}\n\nScenes:\n{listing}", config,
                          "moment scene choice")
        number = re.fullmatch(r"\W*(\d+)\W*", reply)
        chosen = found[int(number[1]) - 1] if number and 1 <= int(number[1]) <= len(found) else None
        _update(obs, output=chosen.payload["summary"] if chosen else None)
    if chosen is None:
        return [], moment
    # The windows holding the chosen window's last passage are that window and the one that continues it.
    following, _ = qdrant_call("scroll", name, lambda: qdrant.scroll(collection_name=name, limit=100, with_payload=True, scroll_filter=models.Filter(
        must=[models.FieldCondition(key="members", match=models.MatchAny(any=[chosen.payload["members"][-1]]))])))
    span = list(dict.fromkeys([*chosen.payload["members"], *(member for scene in following for member in scene.payload["members"])]))
    if set(span) & {row["id"] for row in evidence}:
        return [], moment
    rows = sorted((dict(point.payload or {}) | {"id": str(point.id), "scene_hit": True, "moment_hit": True, "moment": moment,
                                                "scene_summary": chosen.payload["summary"]}
                   for point in qdrant_call("retrieve", collection, lambda: qdrant.retrieve(collection_name=collection, ids=[member for member in span if member not in present], with_payload=True))),
                  key=passage_position)
    for row, score in zip(rows, reranker(config.reranker_model.name, config.reranker_model.revision, quantized=quantized).predict(
            [(question, row["text"]) for row in rows], show_progress_bar=False)):
        row["rerank_score"] = float(score)
    return rows, moment



def moment_scene_hits(question: str, config: ResolvedPipelineConfig, collection: str, qdrant: QdrantClient,
                      evidence: list[dict[str, Any]], present: set[str],
                      *, quantized: bool = False, fast_moment: bool = False
                      ) -> tuple[list[dict[str, Any]], str]:
    """Record the scene-to-passage resolution as a parent for its nested index calls."""
    context = _index_context()
    before = len(context.events) if context is not None else 0
    nested: dict[str, Any] = {"scene_ids": [], "provenance": {}}
    def resolve():
        result = _moment_scene_hits(question, config, collection, qdrant, evidence, present,
                                    quantized=quantized, fast_moment=fast_moment)
        if context is not None:
            children = context.events[before:]
            for event in children:
                if event.get("access_method") == "dense_scene_search":
                    nested["scene_ids"].extend(event.get("returned_index_ids", []))
                    nested["provenance"].update(event.get("provenance", {}))
        return result
    return _run_access(index_id=f"passage_collection:{collection}",
                       access_method="passage_read", access_kind="moment_window_read",
                       operation=resolve,
                       passage_ids=lambda value: [str(row["id"]) for row in value[0]],
                       index_ids=lambda value: list(dict.fromkeys(nested["scene_ids"])),
                       provenance=lambda value: nested["provenance"],
                       result_status=lambda value: "success" if value[0] or nested["scene_ids"] else "empty")
