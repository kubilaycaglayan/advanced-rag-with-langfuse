"""Write the repaired-corpus legacy entity-card snapshot from remapped cache plus fresh windows."""
from __future__ import annotations

import json
import os

from qdrant_client import QdrantClient

from app.indexing.entities import (
    ENTITY_WINDOW,
    _cache_path,
    _extract,
    _read_cache,
    _window_key,
    entity_cards_path,
    merge_entities,
)
from app.indexing.scenes import _release_summary_model, passages_in_order, scene_windows, summary_model
from app.pipelines.resolver import resolve


NEW_COLLECTION = "millennium_books_59b17360dd15df4153a1"


def main() -> None:
    resolved = resolve("v2.34")
    config = resolved.config
    if resolved.index["collection"] != NEW_COLLECTION:
        raise SystemExit(f"v2.34 currently resolves to {resolved.index['collection']}, expected {NEW_COLLECTION}")
    path = entity_cards_path(NEW_COLLECTION, config)
    if path.exists():
        print(json.dumps({"path": str(path), "already_indexed": True}))
        return
    qdrant = QdrantClient(url=os.getenv("QDRANT_URL", "http://127.0.0.1:6334"), timeout=30)
    windows = scene_windows(passages_in_order(qdrant, NEW_COLLECTION), ENTITY_WINDOW, ENTITY_WINDOW)
    cache = _read_cache()
    extracted = []
    fresh = 0
    _cache_path().parent.mkdir(parents=True, exist_ok=True)
    with _cache_path().open("a", encoding="utf-8") as out:
        for index, points in enumerate(windows, 1):
            members = [str(point.id) for point in points]
            key = _window_key(members, config)
            if key not in cache:
                entities, raw = _extract(points, config)
                cache[key] = {
                    "key": key,
                    "members": members,
                    "book": points[0].payload["book"],
                    "entities": entities,
                    "raw": None if entities is not None else raw,
                }
                out.write(json.dumps(cache[key], ensure_ascii=False) + "\n")
                out.flush()
                fresh += 1
                print("FRESH", fresh, f"{index}/{len(windows)}", key[:12], flush=True)
            extracted.append(cache[key])
    if fresh:
        _release_summary_model(config)
    cards = merge_entities(extracted)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(cards), encoding="utf-8")
    temporary.replace(path)
    print(json.dumps({
        "path": str(path),
        "windows": len(windows),
        "fresh_windows": fresh,
        "entities": len(cards["cards"]),
        "edges": len(cards["edges"]),
        "already_indexed": False,
        "model": summary_model(config),
    }, indent=2))


if __name__ == "__main__":
    main()
