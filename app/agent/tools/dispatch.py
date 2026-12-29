"""agent / tools / dispatch responsibilities."""
from __future__ import annotations

from app.agent.state import AgentState
from app.agent.tools.accounts import _tool_true_account
from app.agent.tools.entities import _tool_entity_card
from app.agent.tools.entities import _tool_find_connections
from app.agent.tools.entities import _tool_find_names
from app.agent.tools.reading import _tool_read_chapter
from app.agent.tools.reading import _tool_read_passage
from app.agent.tools.scenes import _tool_read_scene
from app.agent.tools.scenes import _tool_scene_moment
from app.agent.tools.scenes import _tool_scene_search
from app.agent.tools.search import _tool_expand_query
from app.agent.tools.search import _tool_keyword_search
from app.agent.tools.search import _tool_semantic_search
from app.agent.tools.submission import _tool_submit_answer
from app.retrieval.teacher_indexes import tool_get_summary
from app.retrieval.teacher_indexes import tool_search_timeline
from app.cache.intermediate import cache_value as _cache_value
from app.retrieval.passages import passage_index
from app.retrieval.search import keyword_index
from app.index_observability import record_access as _record_access
from app.index_observability import run_access as _run_access
from app.index_observability import current as _current_index_context
from app.index_observability import access_parent as _access_parent
from typing import Any
import time


def _run_tool(state: AgentState, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    tools = {
        "semantic_search": _tool_semantic_search,
        "keyword_search": _tool_keyword_search,
        "expand_query": _tool_expand_query,
        "search_scenes": _tool_scene_search,
        "read_scene": _tool_read_scene,
        "scene_moment": _tool_scene_moment,
        "true_account": _tool_true_account,
        "entity_card": _tool_entity_card,
        "find_connections": _tool_find_connections,
        "find_names": _tool_find_names,
        "read_passage": _tool_read_passage,
        "read_chapter": _tool_read_chapter,
        "get_summary": tool_get_summary,
        "search_timeline": tool_search_timeline,
    }
    if name == "submit_answer":
        return _tool_submit_answer(state, args)
    if name not in tools:
        return {"error": f"unknown tool {name!r}", "tools": sorted([*tools, "submit_answer"])}, False
    if name in {"read_scene", "read_passage", "read_chapter", "entity_card",
                "find_connections", "find_names"}:
        def read() -> dict[str, Any]:
            capture = {"remembered": [], "focused": []}
            previous_capture = state.read_capture
            state.read_capture = capture
            context = _current_index_context()
            event_start = len(context.events) if context is not None else 0
            try:
                payload = tools[name](state, args)
            finally:
                state.read_capture = previous_capture
            access_results = []
            if context is not None:
                by_access_id = {event.get("access_id"): event for event in context.events}
                for event in context.events[event_start:]:
                    if event.get("access_method") not in {"scene_id_lookup", "passage_read"}:
                        continue
                    access_results.append({key: event.get(key) for key in (
                        "index_id", "access_method", "access_kind", "returned_passage_ids",
                        "returned_index_ids", "result_order", "provenance", "status", "error",
                        "source_cache_status")})
                    access_results[-1]["source_access_id"] = event.get("access_id")
                    access_results[-1]["parent_access_method"] = by_access_id.get(event.get("parent_access_id"), {}).get("access_method")
            return {"payload": payload,
                    "remembered_ids": list(dict.fromkeys(capture["remembered"])),
                    "focused_ids": list(dict.fromkeys(capture["focused"])),
                    "access_results": access_results}

        cache_status = ["bypassed"]
        cached = _cache_value("tool_read", name,
            {"collection": state.collection, "question": state.question, "arguments": args},
            input={"tool": name, "arguments": args}, compute=read,
            trace_output=lambda value: value.get("payload"),
            on_cache_status=lambda status: cache_status.__setitem__(0, status))
        cached_at = time.perf_counter()
        cached_entity_event = None
        replay_parent_ids = {}
        if cache_status[0] == "hit":
            context = _current_index_context()
            if context is not None and name in {"entity_card", "find_connections", "find_names"}:
                payload = cached.get("payload") or {}
                passage_ids = []
                index_ids = []
                def collect(value):
                    if isinstance(value, dict):
                        for key, item in value.items():
                            if key in {"passage_id", "support_passage_ids", "passage_ids", "members"}:
                                if isinstance(item, list):
                                    passage_ids.extend(str(x) for x in item)
                                elif item:
                                    passage_ids.append(str(item))
                            if key in {"entity_id", "claim_id", "relationship_id", "entity_ids", "claim_ids"}:
                                if isinstance(item, list):
                                    index_ids.extend(str(x) for x in item)
                                elif item:
                                    index_ids.append(str(item))
                            if key == "fact" and isinstance(item, str):
                                import hashlib
                                index_ids.append("fact:" + hashlib.sha256(item.casefold().encode()).hexdigest())
                            collect(item)
                    elif isinstance(value, list):
                        for item in value:
                            collect(item)
                collect(payload)
                cached_entity_event = _record_access(
                    index_id=f"entity_cards:{state.config.entity_index or 'local'}@{state.config.entity_index_checksum or 'local'}",
                    access_method="entity_card_lookup", access_kind="cached_tool_replay",
                    returned_passage_ids=list(dict.fromkeys(passage_ids)),
                    returned_index_ids=list(dict.fromkeys(index_ids)), cache_status="hit",
                    started=cached_at, ended=cached_at)
                if cached_entity_event:
                    replay_parent_ids["entity_card_lookup"] = cached_entity_event["access_id"]
            if context is not None:
                for cached_event in cached.get("access_results", []):
                    try:
                        parent_id = replay_parent_ids.get(cached_event.get("parent_access_method"))
                        with _access_parent(parent_id):
                            replayed = _record_access(
                                index_id=cached_event["index_id"],
                                access_method=cached_event["access_method"],
                                access_kind=cached_event["access_kind"],
                                returned_passage_ids=cached_event.get("returned_passage_ids"),
                                returned_index_ids=cached_event.get("returned_index_ids"),
                                result_order=cached_event.get("result_order"),
                                provenance=cached_event.get("provenance"),
                                status=cached_event.get("status", "success"),
                                error=cached_event.get("error"), cache_status="hit",
                                source_cache_status=cached_event.get("source_cache_status"),
                                started=cached_at, ended=cached_at)
                        if replayed is not None:
                            replay_parent_ids[cached_event.get("access_method")] = replayed["access_id"]
                            if cached_event.get("source_access_id"):
                                replay_parent_ids[cached_event["source_access_id"]] = replayed["access_id"]
                    except Exception:
                        context.completeness_errors.append("Cached logical access could not be replayed")
        if getattr(state.settings, "backend_dedup_fastpath", False) and cache_status[0] != "hit":
            return cached["payload"], False
        source_cache_status = ["memory_miss"]
        def rehydrate_rows():
            before = keyword_index.cache_info()
            by_id, _ = passage_index(state.collection)
            after = keyword_index.cache_info()
            source_cache_status[0] = "memory_hit" if after.hits > before.hits else "memory_miss"
            return [by_id[identifier] for identifier in cached["remembered_ids"] if identifier in by_id]
        rehydrate_parent = replay_parent_ids.get("scene_id_lookup") or replay_parent_ids.get("entity_card_lookup")
        with _access_parent(rehydrate_parent):
            rows = _run_access(index_id=f"passage_collection:{state.collection}",
                               access_method="passage_read", access_kind="id_read",
                               operation=rehydrate_rows,
                               passage_ids=lambda selected: [str(row["id"]) for row in selected],
                               cache_status=cache_status[0],
                               source_cache_status=lambda: source_cache_status[0])
        state.remember(rows)
        focused = set(cached["focused_ids"])
        state.focus_on([row for row in rows if str(row["id"]) in focused])
        return cached["payload"], False
    return tools[name](state, args), False
