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


def _tool_read_passage(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    wanted = str(args.get("id") or "")
    prune = getattr(state.settings, "prune_unuseful_retrieval", False)
    max_window = 2 if prune else 3
    neighbour_chars = 350 if prune else 500
    before = _int(args, "before", 1, 0, max_window)
    after = _int(args, "after", 1, 0, max_window)
    if getattr(state.settings, "deduplicate_retrievals", False):
        token = wanted.strip().strip("[]").casefold()
        if not token:
            return {"error": "passage id is required"}
        resolved_holder: list[Any] = [None, ""]
        def resolve_and_window(rows):
            matches = [item for item in rows if str(item["id"]).casefold().startswith(token)]
            if not matches:
                resolved_holder[1] = f"no passage starts with {wanted!r}"
                return []
            if len(matches) > 1 and not any(str(item["id"]).casefold() == token for item in matches):
                resolved_holder[1] = f"{wanted!r} matches {len(matches)} passages; give more characters"
                return []
            target = next((item for item in matches if str(item["id"]).casefold() == token), matches[0])
            resolved_holder[0] = target
            section = [item for item in rows if item.get("book_file") == target.get("book_file") and item.get("section") == target.get("section")]
            section.sort(key=passage_position)
            position = next((index for index, item in enumerate(section) if item["id"] == target["id"]), None)
            return section[max(0, (position or 0) - before): (position or 0) + after + 1] if position is not None else [target]
        window = passage_access(state.collection, resolve_and_window, access_kind="window_read")
        row, error = resolved_holder[0], resolved_holder[1]
        if row is None:
            return {"error": error}
        state.remember(window)
        state.focus_on(window)
        target_short = str(row["id"])[:8].casefold()
        all_shorts = [str(item["id"])[:8].casefold() for item in window]
        if all(short in state.shown_full_ids for short in all_shorts):
            return {
                "passage": {"id": target_short, "already_shown_in_full": True},
                "neighbours": [{"id": s, "already_shown_in_full": True} for s in all_shorts if s != target_short],
                "note": "All passages in this window (max before/after is 3) were already shown in full earlier; do not re-read them—call submit_answer if you have enough evidence or run a different search.",
            }
        if target_short in state.shown_full_ids:
            main_entry: dict[str, Any] = {"id": target_short, "already_shown_in_full": True}
        else:
            main_entry = _passage(row, 1600)
            state.shown_full_ids.add(target_short)
        neighbours_out: list[dict[str, Any]] = []
        for item in window:
            if item["id"] == row["id"]:
                continue
            item_short = str(item["id"])[:8].casefold()
            if item_short in state.shown_full_ids:
                neighbours_out.append({"id": item_short, "already_shown_in_full": True})
            else:
                neighbours_out.append(_passage(item, neighbour_chars))
                if len(item.get("text") or "") <= neighbour_chars:
                    state.shown_full_ids.add(item_short)
        payload: dict[str, Any] = {"passage": main_entry, "neighbours": neighbours_out}
        if getattr(state.settings, "smart_index_tools", False):
            from app.agent.latency import scene_context_for_passage
            scenes = scene_context_for_passage(state, str(row["id"]))
            if scenes:
                payload["scene_context"] = scenes
        return payload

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
        payload: dict[str, Any] = {
            "passage": _passage(row, 1600),
            "neighbours": [_passage(item, neighbour_chars) for item in window if item["id"] != row["id"]],
        }
        if getattr(state.settings, "smart_index_tools", False):
            from app.agent.latency import scene_context_for_passage
            scenes = scene_context_for_passage(state, str(row["id"]))
            if scenes:
                payload["scene_context"] = scenes
        return payload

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
    payload: dict[str, Any] = {
        "passage": _passage(row, 1600),
        "neighbours": [_passage(item, neighbour_chars) for item in window if item["id"] != row["id"]],
    }
    if getattr(state.settings, "smart_index_tools", False):
        from app.agent.latency import scene_context_for_passage
        scenes = scene_context_for_passage(state, str(row["id"]))
        if scenes:
            payload["scene_context"] = scenes
    return payload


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
