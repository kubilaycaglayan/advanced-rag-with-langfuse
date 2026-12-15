"""retrieval / scenes responsibilities."""
from __future__ import annotations

from app.indexing.scenes import scene_collection
from app.pipelines.config import ResolvedPipelineConfig
from app.retrieval.search import qdrant_client
from app.index_observability import qdrant_call, run_access
from app.index_observability import record_access
import time
from typing import Any


def scene_lookup(collection: str, config: ResolvedPipelineConfig, wanted: str) -> tuple[Any | None, str]:
    """Resolve a scene id (full or 8-character prefix) against the scene index."""
    wanted = (wanted or "").strip().strip("[]")
    if len(wanted) < 6:
        return None, f"scene id {wanted!r} is too short"
    name = scene_collection(collection, config)
    qdrant = qdrant_client()
    availability_started = time.perf_counter()
    if not qdrant.collection_exists(name):
        ended = time.perf_counter()
        record_access(index_id=f"scene_collection:{name}", access_method="scene_id_lookup",
                      access_kind="id_read", status="error",
                      error="the scene index is not built for this collection",
                      started=availability_started, ended=ended)
        return None, "the scene index is not built for this collection"
    def lookup():
        matches, offset = [], None
        while True:
            batch, offset = qdrant_call("scroll", name, lambda: qdrant.scroll(
                collection_name=name, limit=1000, offset=offset, with_payload=True))
            matches += [point for point in batch if str(point.id).startswith(wanted)]
            if offset is None or len(matches) > 1:
                break
        if len(matches) == 1:
            return matches[0], ""
        if len(matches) > 1:
            return None, f"scene id {wanted!r} is ambiguous ({len(matches)} scenes)"
        return None, f"no scene with id {wanted!r}"
    result = run_access(index_id=f"scene_collection:{name}", access_method="scene_id_lookup",
                        access_kind="id_read", operation=lookup,
                        passage_ids=lambda value: [str(member) for member in
                                                   ((value[0].payload or {}).get("members", []) if value[0] is not None else [])],
                        index_ids=lambda value: [str(value[0].id)] if value[0] is not None else [],
                        provenance=lambda value: ({str(value[0].id): [str(pid) for pid in (value[0].payload or {}).get("members", [])]}
                                                  if value[0] is not None else {}))
    return result
