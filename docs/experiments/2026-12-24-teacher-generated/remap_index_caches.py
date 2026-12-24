"""Remap legacy scene/entity caches from the Dec 22 collection onto the repaired-corpus collection."""
from __future__ import annotations

import json
import os
from pathlib import Path

from qdrant_client import QdrantClient

from app.indexing.entities import ENTITY_WINDOW, _cache_path as entity_cache_path, _window_key
from app.indexing.entities import entity_cards_path
from app.indexing.scenes import _cache_path as scene_cache_path, _summary_key, passages_in_order, scene_windows
from app.pipelines.resolver import resolve


OLD_COLLECTION = "millennium_books_6ceed065d4141e932cac"
NEW_COLLECTION = "millennium_books_59b17360dd15df4153a1"


def passage_identity(payload: dict) -> tuple:
    return (payload.get("book"), payload.get("section"), payload.get("paragraph"),
            payload.get("part"), payload.get("text"))


def load_cache(path: Path) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                rows[row["key"]] = row
    return rows


def members_index(cache: dict[str, dict]) -> dict[tuple[str, ...], dict]:
    by_members: dict[tuple[str, ...], dict] = {}
    for row in cache.values():
        by_members[tuple(row["members"])] = row
    return by_members


def main() -> None:
    resolved = resolve("v2.34")
    config = resolved.config
    if resolved.index["collection"] != NEW_COLLECTION:
        raise SystemExit(f"v2.34 currently resolves to {resolved.index['collection']}, expected {NEW_COLLECTION}")
    qdrant = QdrantClient(url=os.getenv("QDRANT_URL", "http://127.0.0.1:6334"), timeout=30)
    old_points = passages_in_order(qdrant, OLD_COLLECTION)
    new_points = passages_in_order(qdrant, NEW_COLLECTION)

    old_by_identity: dict[tuple, list[str]] = {}
    for point in old_points:
        old_by_identity.setdefault(passage_identity(point.payload), []).append(str(point.id))
    new_to_old: dict[str, str] = {}
    ambiguous = 0
    unmapped_new = 0
    for point in new_points:
        matches = old_by_identity.get(passage_identity(point.payload), [])
        if len(matches) == 1:
            new_to_old[str(point.id)] = matches[0]
        elif len(matches) > 1:
            ambiguous += 1
        else:
            unmapped_new += 1

    scene_cache = load_cache(scene_cache_path())
    entity_cache = load_cache(entity_cache_path())
    scene_by_members = members_index(scene_cache)
    entity_by_members = members_index(entity_cache)

    scene_windows_new = scene_windows(new_points, config.scene_window, config.scene_stride)
    entity_windows_new = scene_windows(new_points, ENTITY_WINDOW, ENTITY_WINDOW)

    scene_appended = 0
    scene_already = 0
    scene_fresh = 0
    scene_path = scene_cache_path()
    with scene_path.open("a", encoding="utf-8") as out:
        for points in scene_windows_new:
            new_members = [str(point.id) for point in points]
            new_key = _summary_key(new_members, config)
            if new_key in scene_cache:
                scene_already += 1
                continue
            if not all(member in new_to_old for member in new_members):
                scene_fresh += 1
                continue
            old_members = tuple(new_to_old[member] for member in new_members)
            old_row = scene_by_members.get(old_members)
            if old_row is None:
                scene_fresh += 1
                continue
            row = dict(old_row)
            row["key"] = new_key
            row["members"] = new_members
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            scene_cache[new_key] = row
            scene_appended += 1

    entity_appended = 0
    entity_already = 0
    entity_fresh = 0
    entity_path = entity_cache_path()
    with entity_path.open("a", encoding="utf-8") as out:
        for points in entity_windows_new:
            new_members = [str(point.id) for point in points]
            new_key = _window_key(new_members, config)
            if new_key in entity_cache:
                entity_already += 1
                continue
            if not all(member in new_to_old for member in new_members):
                entity_fresh += 1
                continue
            old_members = tuple(new_to_old[member] for member in new_members)
            old_row = entity_by_members.get(old_members)
            if old_row is None:
                entity_fresh += 1
                continue
            row = dict(old_row)
            row["key"] = new_key
            row["members"] = new_members
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            entity_cache[new_key] = row
            entity_appended += 1

    report = {
        "old_collection": OLD_COLLECTION,
        "new_collection": NEW_COLLECTION,
        "old_passages": len(old_points),
        "new_passages": len(new_points),
        "mapped_passages": len(new_to_old),
        "unmapped_new_passages": unmapped_new,
        "ambiguous_new_passages": ambiguous,
        "scene_windows": len(scene_windows_new),
        "scene_already_cached": scene_already,
        "scene_remapped": scene_appended,
        "scene_need_fresh": scene_fresh,
        "entity_windows": len(entity_windows_new),
        "entity_already_cached": entity_already,
        "entity_remapped": entity_appended,
        "entity_need_fresh": entity_fresh,
        "entity_snapshot": str(entity_cards_path(NEW_COLLECTION, config)),
        "entity_snapshot_exists": entity_cards_path(NEW_COLLECTION, config).exists(),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
