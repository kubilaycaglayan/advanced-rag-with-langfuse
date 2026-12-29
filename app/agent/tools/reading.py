"""agent / tools / reading responsibilities."""
from __future__ import annotations

from app.agent.protocol import _int
from app.agent.state import AgentState
from app.context.citations import _passage
from app.retrieval.passages import resolve_passage_id
from app.retrieval.passages import passage_access
from app.retrieval.search import passage_position
from app.index_observability import access_parent, find_access_id
from typing import Any
import re


def _read_passage_payload(state: AgentState, row: dict[str, Any], window: list[dict[str, Any]], neighbour_chars: int) -> dict[str, Any]:
    tail_mode = bool(getattr(state.settings, "neighbour_tail_reading", False))
    if not tail_mode:
        neighbours = [_passage(item, neighbour_chars) for item in window if item["id"] != row["id"]]
        entity_context: list[str] = []
    else:
        from app.agent.latency import _location_entity_leads, _tail_passage
        row_idx = next((idx for idx, item in enumerate(window) if item["id"] == row["id"]), None)
        neighbours = []
        for idx, item in enumerate(window):
            if item["id"] == row["id"]:
                continue
            if row_idx is not None and idx == row_idx - 1:
                neighbours.append(_tail_passage(item, max(neighbour_chars, 900), preserve_newlines=True))
            else:
                neighbours.append(_passage(item, neighbour_chars))
        prev_row = window[row_idx - 1] if row_idx is not None and row_idx > 0 else None
        next_row = window[row_idx + 1] if row_idx is not None and row_idx + 1 < len(window) else None
        entity_context, support_passages = _location_entity_leads(
            state, (prev_row, row), next_loc=next_row, only_when_target_unnamed=True
        )
        if support_passages:
            state.remember(support_passages)

    payload: dict[str, Any] = {
        "passage": _passage(row, 1600),
        "neighbours": neighbours,
    }
    if entity_context:
        payload["entity_context"] = ["Entity-card canonical names for preceding context:", *entity_context]
    if getattr(state.settings, "smart_index_tools", False):
        from app.agent.latency import scene_context_for_passage
        scenes = scene_context_for_passage(state, str(row["id"]))
        if scenes:
            payload["scene_context"] = scenes
    return payload


def _tool_read_passage(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    wanted = str(args.get("id") or "")
    prune = getattr(state.settings, "prune_unuseful_retrieval", False)
    max_window = 2 if prune else 3
    neighbour_chars = 350 if prune else 500
    before = _int(args, "before", 1, 0, max_window)
    after = _int(args, "after", 1, 0, max_window)
    if getattr(state.settings, "backend_dedup_fastpath", False):
        from app.retrieval.passages import passage_lookup_tables
        token = wanted.strip().strip("[]").casefold()
        if not token:
            return {"error": "passage id is required"}
        resolved_holder: list[Any] = [None, ""]
        def fast_resolve_and_window(_rows):
            by_id, by_short, by_section, pos_by_id = passage_lookup_tables(state.collection)
            target = by_id.get(wanted.strip().strip("[]"))
            if target is None:
                if len(token) == 8:
                    matches = by_short.get(token, [])
                else:
                    matches = [item for item in _rows if str(item["id"]).casefold().startswith(token)]
                if not matches:
                    resolved_holder[1] = f"no passage with id {wanted!r}"
                    return []
                if len(matches) > 1:
                    resolved_holder[1] = f"id {wanted!r} is ambiguous ({len(matches)} passages)"
                    return []
                target = matches[0]
            resolved_holder[0] = target
            loc = pos_by_id.get(str(target["id"]))
            if loc is None:
                return [target]
            sec_key, position = loc
            section = by_section[sec_key]
            return section[max(0, position - before): position + after + 1]
        window = passage_access(state.collection, fast_resolve_and_window, access_kind="window_read")
        row, error = resolved_holder[0], resolved_holder[1]
        if row is None:
            return {"error": error}
        state.remember(window)
        state.focus_on(window)
        return _read_passage_payload(state, row, window, neighbour_chars)

    row, error = resolve_passage_id(state.collection, wanted)
    if row is None:
        return {"error": error}
    def read_window(rows):
        section = [item for item in rows if item.get("book_file") == row.get("book_file") and item.get("section") == row.get("section")]
        section.sort(key=passage_position)
        position = next((index for index, item in enumerate(section) if item["id"] == row["id"]), None)
        return section[max(0, (position or 0) - before): (position or 0) + after + 1] if position is not None else [row]
    parent_id = find_access_id(access_method="passage_read", returned_passage_id=str(row["id"]))
    with access_parent(parent_id):
        window = passage_access(state.collection, read_window, access_kind="window_read")
    state.remember(window)
    state.focus_on(window)
    return _read_passage_payload(state, row, window, neighbour_chars)


def _tool_read_chapter(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    book = str(args.get("book") or "").strip()
    chapter = str(args.get("chapter") or "").strip()
    if not book or not chapter:
        return {"error": "book and chapter are required"}
    offset = _int(args, "offset", 0, 0, 200)
    limit = _int(args, "limit", 8, 1, 12)
    def read_chapter(rows):
        books = sorted({row.get("book") or "" for row in rows})
        matched_books = [title for title in books if book.casefold() in title.casefold()]
        if len(matched_books) != 1:
            return {"error": f"book {book!r} matched {len(matched_books)} books", "books": books}
        title = matched_books[0]
        in_book = [row for row in rows if row.get("book") == title]
        chapters = sorted({row.get("chapter") or "" for row in in_book})
        if re.fullmatch(r"\d+", chapter):
            matched = [name for name in chapters if re.match(rf"CHAPTER\s+{chapter}\b", name, re.I)]
        else:
            matched = [name for name in chapters if chapter.casefold() in name.casefold()]
        if len(matched) != 1:
            return {"error": f"chapter {chapter!r} matched {len(matched)} chapters", "chapters": chapters}
        chapter_name = matched[0]
        paragraphs = sorted((row for row in in_book if row.get("chapter") == chapter_name), key=passage_position)
        return {"book": title, "chapter": chapter_name, "total_paragraphs": len(paragraphs),
                "rows": paragraphs[offset: offset + limit], "offset": offset}
    result = passage_access(state.collection, read_chapter, access_kind="chapter_read",
                            returned_ids=lambda value: [str(row["id"]) for row in value.get("rows", [])],
                            result_status=lambda value: "error" if value.get("error") else ("empty" if not value.get("rows") else "success"))
    if result.get("error"):
        return {key: value for key, value in result.items() if key != "rows"}
    title, chapter_name, total, window = (result["book"], result["chapter"],
                                          result["total_paragraphs"], result["rows"])
    state.remember(window)
    return {"book": title, "chapter": chapter_name, "total_paragraphs": total, "offset": offset,
            "passages": [_passage(row, 500) for row in window],
            "note": "call again with a larger offset to continue"}
