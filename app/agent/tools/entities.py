"""agent / tools / entities responsibilities."""
from __future__ import annotations

from app.agent.state import AgentState
from app.indexing.entities import _cache_path as entity_cache_path
from app.indexing.entities import entity_cards_path
from app.entity_cards.readers import selected_cards
from app.entity_cards.readers import record_entity_lookup
from app.retrieval.entities import connection_pairs
from app.retrieval.entities import fact_sources
from app.retrieval.entities import rank_facts
from app.retrieval.entities import resolve_entity
from app.retrieval.passages import passage_access
from app.retrieval.search import entity_cards
from app.retrieval.search import keywords
from app.retrieval.search import name_pairs
from app.index_observability import access_parent, current as current_index_context
from typing import Any
import difflib
import hashlib
import time


def _tool_find_connections(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    first_name = str(args.get("person_a") or "").strip()
    second_name = str(args.get("person_b") or "").strip()
    if not first_name or not second_name:
        return {"error": "person_a and person_b are required"}
    data = selected_cards(state.collection, state.config)
    if data is None:
        return {"error": "entity cards are not built for this collection"}
    if data.get("format") == "entity-claims-v2":
        from app.entity_cards.readers import tool_connections
        return tool_connections(state, args, data)
    lookup_started = time.perf_counter()
    first, second = resolve_entity(data, first_name), resolve_entity(data, second_name)
    if first is None or second is None:
        missing = first_name if first is None else second_name
        close = difflib.get_close_matches(missing.casefold(), [card["key"] for card in data["cards"]], n=4, cutoff=0.6)
        record_entity_lookup(index_ids=close, provenance={}, started=lookup_started, status="empty")
        return {"error": f"no entity card for {missing!r}", "close_names": close}
    facts, edges = connection_pairs(data, first, second)
    context = current_index_context()
    entity_parent = next((event["access_id"] for event in reversed(context.events)
                          if event.get("access_method") == "entity_card_artifact_read"), None) if context else None
    with access_parent(entity_parent):
        sources = fact_sources(str(entity_cache_path()))
    selected_fact_rows = facts[:6]
    source_ids = [member for row in selected_fact_rows for member in sources.get(row["fact"].casefold(), [])]
    lookup_provenance = {
        "fact:" + hashlib.sha256(row["fact"].casefold().encode()).hexdigest():
            list(sources.get(row["fact"].casefold(), []))
        for row in selected_fact_rows
    }
    lookup_provenance.update({str(edge.get("relationship_id") or "edge:" + hashlib.sha256(
        str(edge.get("text") or "").encode()).hexdigest()): list(edge.get("members", []))
        for edge in edges})
    lookup = record_entity_lookup(index_ids=[first, second, *lookup_provenance.keys()],
                                  provenance=lookup_provenance, started=lookup_started,
                                  status="success" if lookup_provenance else "empty")
    member_ids = list(dict.fromkeys([*source_ids, *(member for edge in edges for member in edge.get("members", []))]))
    available_ids = set()
    def read_support(all_rows):
        available_ids.update(str(row["id"]) for row in all_rows)
        by_id = {str(row["id"]): row for row in all_rows}
        return list({member: by_id[member] for member in member_ids if member in by_id}.values())
    with access_parent(lookup["access_id"] if lookup else entity_parent):
        rows = passage_access(state.collection, read_support, access_kind="entity_support_read")
    shown_facts = [row | {"passage_ids": [member[:8] for member in sources.get(row["fact"].casefold(), [])
                                           if member in available_ids][:6]}
                   for row in selected_fact_rows]
    state.remember(rows)
    shown = [{key: value for key, value in edge.items() if key != "members"} for edge in edges[:4]]
    return {"person_a": first, "person_b": second, "facts": shown_facts, "edges": shown,
            "passage_ids": [str(row["id"])[:8] for row in rows[:6]],
            "note": "facts carry passage_ids when the source window is known; read_passage opens one, search_scenes with both names finds their scene"}


def _tool_entity_card(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("name") or "").strip()
    if not name:
        return {"error": "name is required"}
    data = selected_cards(state.collection, state.config)
    if data is None:
        return {"error": "entity cards are not built for this collection"}
    if data.get("format") == "entity-claims-v2":
        from app.entity_cards.readers import tool_card
        return tool_card(state, args, data)
    lookup_started = time.perf_counter()
    key = resolve_entity(data, name)
    if key is None:
        close = difflib.get_close_matches(name.casefold(), [card["key"] for card in data["cards"]], n=4, cutoff=0.6)
        record_entity_lookup(index_ids=close, provenance={}, started=lookup_started, status="empty")
        return {"error": f"no entity card for {name!r}", "close_names": close}
    card = next(card for card in data["cards"] if card["key"] == key)
    member_ids = card.get("members", [])[:6]
    lookup = record_entity_lookup(index_ids=[key], provenance={key: list(member_ids)},
                                  started=lookup_started)
    def read_members(all_rows):
        by_id = {str(row["id"]): row for row in all_rows}
        return [{**by_id[member], "id": str(member)} for member in member_ids if member in by_id]
    context = current_index_context()
    entity_parent = next((event["access_id"] for event in reversed(context.events)
                          if event.get("access_method") == "entity_card_lookup"), None) if context else None
    with access_parent(entity_parent):
        rows = passage_access(state.collection, read_members, access_kind="entity_support_read")
    state.remember(rows)
    about = str(args.get("about") or state.question)
    links = []
    for edge in data.get("edges", []):
        if key not in (edge.get("from"), edge.get("to")):
            continue
        other = edge.get("to") if edge.get("from") == key else edge.get("from")
        if not other or other == key:
            continue
        links.append({"other_name": other, "relation": edge.get("relation"), "fact": (edge.get("text") or "")[:220],
                      "passage_ids": [str(member)[:8] for member in edge.get("members", [])[:3]]})
    words = {word for word in keywords(about) if len(word) >= 3}
    links.sort(key=lambda link: (-sum(1 for word in words if word in keywords(f"{link['relation']} {link['fact']}")),
                                 link["relation"] or ""))
    return {"name": key, "mentions": card.get("mentions"), "facts": rank_facts(card.get("facts", []), about),
            "links": links[:10], "passage_ids": [str(row["id"])[:8] for row in rows[:6]],
            "note": "passage_ids are legacy extraction context, not claim-specific evidence"}


def _tool_find_names(state: AgentState, args: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("name") or "").strip()
    if not name:
        return {"error": "name is required"}
    return find_names(name, state.collection)


def find_names(name: str, collection: str) -> dict[str, Any]:
    pairs, words = name_pairs(collection)
    close = difflib.get_close_matches(name, list(words), n=6, cutoff=0.55)
    matches = []
    for word in close:
        full, count, total = pairs.get(word, (word, 0, 0))
        matches.append({"book_spelling": word, "full_name": full, "mentions": words[word],
                        "as_full_name": count, "same": word.casefold() == name.casefold()})
    likely = next((match for match in matches if not match["same"] and match["mentions"] >= 20), None)
    payload = {"name": name, "matches": matches,
               "note": "the books spell names this way; search with a full_name or book_spelling"}
    if likely:
        payload["likely"] = likely["full_name"]
        payload["note"] = (f"{name!r} is not a name the books use; the likely person is {likely['full_name']}. "
                           f"Continue with that name instead of answering that the character does not exist.")
    return payload
