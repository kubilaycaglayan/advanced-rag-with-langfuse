"""retrieval / passages responsibilities."""
from __future__ import annotations

from app.retrieval.search import keyword_index
from app.retrieval.search import passage_position
from app.index_observability import run_access as _run_access
from functools import lru_cache
from typing import Any


@lru_cache(maxsize=4)
def _cached_tables(collection: str, rows_id: int) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, list[dict[str, Any]]],
    dict[tuple[Any, Any], list[dict[str, Any]]],
    dict[str, tuple[tuple[Any, Any], int]],
]:
    rows = keyword_index(collection)[0]
    by_id: dict[str, dict[str, Any]] = {}
    by_short: dict[str, list[dict[str, Any]]] = {}
    by_section: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    for row in rows:
        rid = str(row["id"])
        by_id[rid] = row
        by_short.setdefault(rid[:8].casefold(), []).append(row)
        by_section.setdefault((row.get("book_file"), row.get("section")), []).append(row)
    pos_by_id: dict[str, tuple[tuple[Any, Any], int]] = {}
    for key, section in by_section.items():
        section.sort(key=passage_position)
        for idx, item in enumerate(section):
            pos_by_id[str(item["id"])] = (key, idx)
    return by_id, by_short, by_section, pos_by_id


def passage_lookup_tables(collection: str) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, list[dict[str, Any]]],
    dict[tuple[Any, Any], list[dict[str, Any]]],
    dict[str, tuple[tuple[Any, Any], int]],
]:
    rows = keyword_index(collection)[0]
    return _cached_tables(collection, id(rows))


def passage_index(collection: str) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    rows = keyword_index(collection)[0]
    return {row["id"]: row for row in rows}, rows


def passage_access(collection: str, operation, *, access_kind: str = "memory_index_lookup",
                   returned_ids=None, result_status=None):
    """Run a selected in-memory passage-index lookup and record only its result rows."""
    cache_state = ["memory_miss"]
    def lookup():
        before = keyword_index.cache_info()
        _, rows = passage_index(collection)
        after = keyword_index.cache_info()
        cache_state[0] = "memory_hit" if after.hits > before.hits else "memory_miss"
        return operation(rows)
    return _run_access(index_id=f"passage_collection:{collection}", access_method="passage_read",
                       access_kind=access_kind, operation=lookup,
                       passage_ids=(returned_ids or (lambda rows: [str(row["id"]) for row in rows
                                                                   if isinstance(row, dict) and row.get("id")])),
                       cache_status=lambda: cache_state[0], result_status=result_status)


def resolve_passage_id(collection: str, wanted: str) -> tuple[dict[str, Any] | None, str]:
    """Resolve a full or 8-character id; return (row, error)."""
    wanted = (wanted or "").strip().strip("[]")
    cache_status = ["memory_miss"]
    def resolve():
        before = keyword_index.cache_info()
        by_id, _ = passage_index(collection)
        after = keyword_index.cache_info()
        cache_status[0] = "memory_hit" if after.hits > before.hits else "memory_miss"
        if wanted in by_id:
            return by_id[wanted], ""
        matches = [row for key, row in by_id.items() if key.startswith(wanted)] if len(wanted) >= 6 else []
        if len(matches) == 1:
            return matches[0], ""
        if len(matches) > 1:
            return None, f"id {wanted!r} is ambiguous ({len(matches)} passages)"
        return None, f"no passage with id {wanted!r}"
    return _run_access(index_id=f"passage_collection:{collection}", access_method="passage_read",
                       access_kind="id_read", operation=resolve,
                       passage_ids=lambda value: [str(value[0]["id"])] if value[0] is not None else [],
                       cache_status=lambda: cache_status[0])


def scene_member_rows(collection: str, members: list[str]) -> list[dict[str, Any]]:
    """The scene's passages in reading order (a window is stored in order, but never trust storage order)."""
    cache_status = ["memory_miss"]
    def read():
        before = keyword_index.cache_info()
        by_id, _ = passage_index(collection)
        after = keyword_index.cache_info()
        cache_status[0] = "memory_hit" if after.hits > before.hits else "memory_miss"
        rows = [by_id[member] | {"id": member} for member in members if member in by_id]
        return sorted(rows, key=passage_position)
    return _run_access(index_id=f"passage_collection:{collection}", access_method="passage_read",
                       access_kind="member_read", operation=read,
                       passage_ids=lambda rows: [str(row["id"]) for row in rows],
                       cache_status=lambda: cache_status[0])
