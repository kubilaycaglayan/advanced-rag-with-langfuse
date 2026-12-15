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
from app.cache.intermediate import cache_value as _cache_value
from app.retrieval.passages import passage_index
from app.retrieval.search import keyword_index
from app.index_observability import record_access as _record_access
from app.index_observability import run_access as _run_access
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
            try:
                payload = tools[name](state, args)
            finally:
                state.read_capture = previous_capture
            return {"payload": payload,
                    "remembered_ids": list(dict.fromkeys(capture["remembered"])),
                    "focused_ids": list(dict.fromkeys(capture["focused"]))}

        tool_started = time.perf_counter()
        cache_status = ["bypassed"]
        cached = _cache_value("tool_read", name,
            {"collection": state.collection, "question": state.question, "arguments": args},
            input={"tool": name, "arguments": args}, compute=read,
            trace_output=lambda value: value.get("payload"),
            on_cache_status=lambda status: cache_status.__setitem__(0, status))
        cached_at = time.perf_counter()
        source_cache_status = ["memory_miss"]
        def rehydrate_rows():
            before = keyword_index.cache_info()
            by_id, _ = passage_index(state.collection)
            after = keyword_index.cache_info()
            source_cache_status[0] = "memory_hit" if after.hits > before.hits else "memory_miss"
            return [by_id[identifier] for identifier in cached["remembered_ids"] if identifier in by_id]
        rows = _run_access(index_id=f"passage_collection:{state.collection}",
                           access_method="passage_read", access_kind="id_read",
                           operation=rehydrate_rows,
                           passage_ids=lambda selected: [str(row["id"]) for row in selected],
                           cache_status=cache_status[0],
                           source_cache_status=lambda: source_cache_status[0])
        # A tool-result cache hit bypasses the original index helpers. Retain the
        # logical operation and evidence IDs from the cached, bounded result.
        if cache_status[0] == "hit":
            if name in {"entity_card", "find_connections", "find_names"}:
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
                            collect(item)
                    elif isinstance(value, list):
                        for item in value:
                            collect(item)
                collect(payload)
                _record_access(index_id=f"entity_cards:{state.config.entity_index or 'local'}@{state.config.entity_index_checksum or 'local'}",
                               access_method="entity_card_lookup", access_kind="artifact_read",
                               returned_passage_ids=list(dict.fromkeys(passage_ids)),
                               returned_index_ids=list(dict.fromkeys(index_ids)), cache_status="hit",
                               started=tool_started, ended=cached_at)
        state.remember(rows)
        focused = set(cached["focused_ids"])
        state.focus_on([row for row in rows if str(row["id"]) in focused])
        return cached["payload"], False
    return tools[name](state, args), False
